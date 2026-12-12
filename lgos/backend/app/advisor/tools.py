"""Advisor tools: permission-scoped, read-only data access plus draft-only actions.

Each tool declares the permission it needs and the module it belongs to. The model is only ever offered
tools the current user may use, and every tool runs *as that user* (same Principal, same scope checks as
the HTTP API). Nothing here can approve, execute, pay, sentence or sign – drafts go to a human.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.authz import Principal

SENSITIVE_KEYS = {"monthly_salary", "monthly_payroll", "password_hash", "mfa_secret"}


@dataclass
class Tool:
    name: str
    description: str
    permission: str
    module: str
    parameters: dict
    handler: Callable[[Session, Principal, dict], Any]
    writes_draft: bool = False

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}


def _obj(props: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props or {}, "required": required or [], "additionalProperties": False}


def redact(value: Any, p: Principal, removed: list[str]) -> Any:
    """Defence in depth: drop sensitive keys the user may not see, even if a handler forgot to."""
    can_sensitive = p.has_any("hr.sensitive.read")
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in SENSITIVE_KEYS and (not can_sensitive or k in ("password_hash", "mfa_secret")):
                if v is not None:
                    removed.append(k)
                continue
            out[k] = redact(v, p, removed)
        return out
    if isinstance(value, list):
        return [redact(v, p, removed) for v in value]
    return value


# ---------------------------------------------------------------- handlers (reuse the HTTP layer's logic)
def _org_structure(db, p, a):
    from app.org.api import list_units
    units = list_units(include_archived=bool(a.get("include_archived")), p=p, db=db)
    keep = ("id", "code", "name_ar", "name_en", "type_key", "type_kind", "admin_parent_id", "financial_parent_id",
            "oversight_parent_id", "independence", "status", "employees", "budget", "open_requests", "projects")
    return {"units": [{k: u.get(k) for k in keep} for u in units]}, [{"table": "org_units", "records": len(units)}]


def _unit_profile(db, p, a):
    from app.org.api import unit_detail
    d = unit_detail(int(a["unit_id"]), p=p, db=db)
    return d, [{"table": "org_units", "id": a["unit_id"]}, {"table": "positions/budget_lines", "unit_id": a["unit_id"]}]


def _performance(db, p, a):
    from datetime import date

    from sqlalchemy import func, select

    from app.dashboard.api import unit_performance
    from app.finance.models import BudgetLine
    year = db.scalar(select(func.max(BudgetLine.year))) or date.today().year
    rows = unit_performance(db, p, year)
    return {"year": year, "units": rows,
            "method": "score = mean of available: SLA compliance, project on-track share, budget execution "
                      "vs. share of year elapsed, satisfaction/5"}, [
        {"table": "service_requests", "window": "180 days"}, {"table": "budget_lines", "year": year},
        {"table": "projects", "filter": "in progress / on hold"}]


def _budget(db, p, a):
    from app.domain_api import finance_summary
    r = finance_summary(year=a.get("year"), p=p, db=db)
    if a.get("unit_id"):
        r["by_unit"] = [x for x in r["by_unit"] if x["unit_id"] == int(a["unit_id"])]
    return r, [{"table": "budget_lines", "year": r["year"]}, {"table": "revenues", "year": r["year"]}]


def _projects(db, p, a):
    from app.domain_api import list_projects
    rows = list_projects(status=None, delayed_only=bool(a.get("delayed_only")), unit_id=a.get("unit_id"), p=p, db=db)
    return {"projects": rows}, [{"table": "projects", "records": [r["id"] for r in rows]}]


def _services(db, p, a):
    from app.domain_api import service_stats
    r = service_stats(days=int(a.get("days", 90)), p=p, db=db)
    return r, [{"table": "service_requests", "window_days": r["days"]}]


def _companies(db, p, a):
    from app.domain_api import list_companies
    rows = list_companies(p=p, db=db)
    return {"companies": rows}, [{"table": "companies", "records": [c["id"] for c in rows]},
                                 {"table": "company_financials"}]


def _districts(db, p, a):
    from app.ops.api import districts
    rows = districts(p=p, db=db)
    return {"districts": rows, "note": "requests attributed to districts by location (PostGIS)"}, [
        {"table": "districts"}, {"table": "service_requests"}, {"table": "projects"}, {"table": "violations"},
        {"table": "incidents"}]


def _hr(db, p, a):
    from app.domain_api import hr_summary
    rows = hr_summary(p=p, db=db)
    if a.get("unit_id"):
        rows = [r for r in rows if r["unit_id"] == int(a["unit_id"])]
    return {"units": rows}, [{"table": "employees"}, {"table": "positions"}]


def _search_memory(db, p, a):
    from app.memory.api import search
    rows = search(q=str(a["query"]), p=p, db=db)
    return {"results": rows}, [{"table": r["type"] + "s", "id": r["id"]} for r in rows]


def _decision(db, p, a):
    from app.memory.api import get_decision
    d = get_decision(int(a["decision_id"]), p=p, db=db)
    return d, [{"table": "decisions", "id": d["id"], "ref": d["ref"]}]


def _directives(db, p, a):
    from app.memory.api import list_directives
    rows = list_directives(status=None, overdue_only=bool(a.get("overdue_only")), p=p, db=db)
    rows = [r for r in rows if r["status"] in ("open", "in_progress")]
    return {"directives": rows}, [{"table": "directives", "records": [r["id"] for r in rows]}]


def _simulate(db, p, a):
    from app.simulator import engine
    from app.simulator.api import _check
    _check(p, a.get("inputs") or {}, a["kind"])
    r = engine.run(db, a["kind"], a.get("inputs") or {}, a.get("assumptions"))
    return r, r["sources"]


def _draft_decision(db, p, a):
    from app.core import audit
    from app.memory.api import DecisionIn, LinkIn, create_decision
    links = [LinkIn(entity_type="org_unit", entity_id=int(u)) for u in a.get("unit_ids") or []]
    for link in links:
        if not p.can("memory.write", link.entity_id):
            raise HTTPException(403, f"no memory.write on unit {link.entity_id}")
    d = create_decision(db, DecisionIn(title=a["title"], kind=a.get("kind", "administrative"), context=a["context"],
                                       options=a.get("options") or [], decision_text=a["decision_text"],
                                       rationale=a["rationale"], links=links), p.id, source="advisor_draft")
    audit.record(db, actor=p, action="advisor.draft_decision", entity_type="decision", entity_id=d.id,
                 summary=f"Advisor drafted decision {d.ref} for {p.full_name} (requires human review)")
    db.commit()
    return {"created": "draft_decision", "id": d.id, "ref": d.ref, "status": d.status,
            "next_step": "The user must review, edit and propose it; a different authorised person approves it.",
            "link": f"/memory/decisions/{d.id}"}, [{"table": "decisions", "id": d.id}]


def _draft_plan(db, p, a):
    from app.core import audit
    from app.db import jsonable
    from app.restructuring import engine
    from app.restructuring.api import OperationIn, PlanIn, _check_scope, new_plan
    plan = new_plan(db, p.id, PlanIn(title=a["title"], justification=a["justification"],
                                     operations=[OperationIn(**o) for o in a.get("operations") or []]),
                    source="advisor_draft")
    _check_scope(p, "org.restructure.draft", plan)
    report = engine.preview(db, plan, p.id)
    plan.preview = jsonable(report)
    audit.record(db, actor=p, action="advisor.draft_plan", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Advisor drafted restructuring plan {plan.ref} for {p.full_name} (draft only)")
    db.commit()
    return {"created": "draft_restructuring_plan", "id": plan.id, "ref": plan.ref, "status": "draft",
            "preview_ok": report["ok"], "problems": report.get("problems", []), "summary": report.get("summary"),
            "next_step": "Draft only. The author must submit it; a different authorised person approves; execution is separate.",
            "link": f"/restructuring/{plan.id}"}, [{"table": "restructuring_plans", "id": plan.id}]


# ---------------------------------------------------------------- phase 2 tools (read-only, same scope rules as the API)
def _cases(db, p, a):
    from app.workflow.api import stats
    return stats(db, p)


def _procurement(db, p, a):
    from app.procurement.api import contracts, summary
    out = summary(db, p)
    out["expiring_contracts"] = [c for c in contracts(None, db, p) if c["expiring_soon"]][:15]
    return out


def _knowledge(db, p, a):
    from app.search.semantic import search
    return search(db, p, a["query"], int(a.get("k") or 8))


def _court_stats(db, p, a):
    from app.judiciary.api import stats
    return stats(db, p)


def _safety(db, p, a):
    from app.police.api import stats
    return stats(int(a.get("days") or 90), db, p)


def _findings(db, p, a):
    from app.oversight.api import findings
    return findings("open", db, p)


def _hr_ops(db, p, a):
    from app.hr.ops_api import attendance_summary
    return attendance_summary(int(a.get("days") or 30), db, p)


TOOLS: list[Tool] = [
    Tool("get_org_structure", "Organisational units with their administrative, financial and oversight parents, "
         "headcount, current budget, open requests and active projects.", "org.read", "org",
         _obj({"include_archived": {"type": "boolean"}}), _org_structure),
    Tool("get_unit_profile", "Detailed profile of one unit: parents, children, positions, budget lines.", "org.read", "org",
         _obj({"unit_id": {"type": "integer"}}, ["unit_id"]), _unit_profile),
    Tool("get_unit_performance", "Performance of the top-level units: SLA compliance, satisfaction, budget execution, "
         "delayed projects and a composite score.", "org.read", "org", _obj(), _performance),
    Tool("get_budget_summary", "Budget allocation, spending, execution rate by category and unit, revenues and monthly "
         "spend for a fiscal year.", "finance.read", "finance",
         _obj({"year": {"type": "integer"}, "unit_id": {"type": "integer"}}), _budget),
    Tool("list_projects", "Projects with cost, schedule gap, delay and priority. Optionally only delayed ones or one unit.",
         "projects.read", "projects", _obj({"delayed_only": {"type": "boolean"}, "unit_id": {"type": "integer"}}), _projects),
    Tool("get_service_stats", "Service requests and complaints by type: volume, open, overdue, SLA compliance, satisfaction.",
         "services.read", "services", _obj({"days": {"type": "integer", "minimum": 7, "maximum": 730}}), _services),
    Tool("list_companies", "Local-government companies: ownership, relationship, capital, financials by year.",
         "companies.read", "companies", _obj(), _companies),
    Tool("get_district_report", "Per-district population, open requests, complaints, violations, incidents, active "
         "projects, investment per resident, requests per 10k residents.", "ops.read", "ops", _obj(), _districts),
    Tool("get_hr_summary", "Headcount and management positions per unit (payroll only if the user may see salaries).",
         "hr.read", "hr", _obj({"unit_id": {"type": "integer"}}), _hr),
    Tool("search_institutional_memory", "Search past decisions (with their outcomes), lessons learned and directives.",
         "memory.read", "memory", _obj({"query": {"type": "string"}}, ["query"]), _search_memory),
    Tool("get_decision", "Full record of one decision: context, options, rationale, expected and actual outcomes.",
         "memory.read", "memory", _obj({"decision_id": {"type": "integer"}}, ["decision_id"]), _decision),
    Tool("list_open_directives", "Open directives from leadership and their progress.", "memory.read", "memory",
         _obj({"overdue_only": {"type": "boolean"}}), _directives),
    Tool("run_simulation", "Run the policy simulator. kind: merge {unit_ids, target_id} | corporatize {unit_id, mode: "
         "corporatize|outsource} | budget_cut {pct, unit_id?, category?, protect_payroll?} | new_unit {name_en, name_ar, "
         "staffing:[{title,count,monthly_salary?,management?}], transfer_from?}. Returns conservative/base/optimistic "
         "results, assumptions and sources.", "simulator.run", "simulator",
         _obj({"kind": {"type": "string", "enum": ["merge", "corporatize", "budget_cut", "new_unit"]},
               "inputs": {"type": "object"}, "assumptions": {"type": "object"}}, ["kind", "inputs"]), _simulate),
    Tool("draft_decision", "Create a DRAFT decision record for the user to review. Never approves anything.",
         "memory.write", "memory",
         _obj({"title": {"type": "string"}, "kind": {"type": "string"}, "context": {"type": "string"},
               "decision_text": {"type": "string"}, "rationale": {"type": "string"},
               "options": {"type": "array", "items": {"type": "object"}},
               "unit_ids": {"type": "array", "items": {"type": "integer"}}},
              ["title", "context", "decision_text", "rationale"]), _draft_decision, writes_draft=True),
    Tool("draft_restructuring_plan", "Create a DRAFT restructuring plan (with impact preview) for human review. "
         "operations: [{op_type, params}] where op_type is one of create_unit, rename_unit, move_unit, detach_to_head, "
         "merge_units {source_ids,target_id}, split_unit, convert_to_authority, convert_to_company, archive_unit. "
         "Cannot submit, approve or execute.", "org.restructure.draft", "restructuring",
         _obj({"title": {"type": "string"}, "justification": {"type": "string"},
               "operations": {"type": "array", "items": {"type": "object"}}}, ["title", "justification", "operations"]),
         _draft_plan, writes_draft=True),
    Tool("get_cases_overview", "Applications/permits (workflow cases) per service: open, overdue, approved, rejected, "
         "average cycle time, escalations.", "workflow.read", "workflow", _obj(), _cases),
    Tool("get_procurement_overview", "Budget available vs committed and spent, purchase requests pending, open tenders, active "
         "contracts and those expiring within 60 days.", "procurement.read", "procurement", _obj(), _procurement),
    Tool("search_knowledge", "Semantic search over decisions, lessons, directives, enacted regulations and projects "
         "(permission-filtered). Use for 'have we done this before?' questions.", "memory.read", "memory",
         _obj({"query": {"type": "string"}, "k": {"type": "integer"}}, ["query"]), _knowledge),
    Tool("get_court_statistics", "AGGREGATE court statistics only (counts, durations, appeal outcomes). Case details are "
         "never available to the executive.", "judiciary.stats", "judiciary", _obj(), _court_stats),
    Tool("get_public_safety_indicators", "Place-based public-safety aggregates by district/category/hour and patrol coverage. "
         "No individuals exist in this data.", "police.read", "police", _obj({"days": {"type": "integer"}}), _safety),
    Tool("list_open_audit_findings", "Open audit findings visible to the user, with severity and deadlines.",
         "oversight.respond", "oversight", _obj(), _findings),
    Tool("get_attendance_summary", "Attendance and punctuality rates per unit.", "hr.read", "hr",
         _obj({"days": {"type": "integer"}}), _hr_ops),
]

BY_NAME = {t.name: t for t in TOOLS}


def available(p: Principal, modules: set[str]) -> list[Tool]:
    return [t for t in TOOLS if t.module in modules and p.has_any(t.permission)]
