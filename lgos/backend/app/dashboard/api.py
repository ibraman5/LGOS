"""Executive Command Center.

One endpoint assembles the decision-maker's picture. Sections appear only when the user's permissions
allow them, so the governor sees everything while a finance minister sees finance and a works minister
sees their projects – same page, different scope. Every figure carries a `link` to the screen (and
underlying records) behind it, so a click goes from indicator to source.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.core.deps import current_principal, enabled_modules
from app.core.models import DashboardPref, GovernmentProfile
from app.db import get_db
from app.finance.models import BudgetLine, MonthlySpend, Revenue
from app.hr.models import Employee
from app.memory.models import Decision, Directive
from app.ops.api import district_stats
from app.ops.models import Incident, ServiceRequest
from app.org.models import OrgUnit, OrgUnitType
from app.projects.models import Project
from app.restructuring.models import RestructuringPlan

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


def _f(x) -> float:
    return float(x or 0)


def top_units(db: Session) -> list[OrgUnit]:
    """The units directly under the head of government (ministries / main departments)."""
    root = db.scalar(select(OrgUnit).join(OrgUnitType).where(
        OrgUnit.admin_parent_id.is_(None), OrgUnitType.kind == "executive_office", OrgUnit.status == "active"))
    if root is None:
        return list(db.scalars(select(OrgUnit).where(OrgUnit.admin_parent_id.is_(None), OrgUnit.status == "active")))
    return list(db.scalars(select(OrgUnit).where(OrgUnit.admin_parent_id == root.id, OrgUnit.status == "active")
                           .order_by(OrgUnit.code)))


def unit_performance(db: Session, p: Principal, year: int) -> list[dict]:
    """Composite performance per top-level unit (its whole subtree), from services, budget and projects."""
    org = p.org
    now = datetime.now(UTC)
    since = now - timedelta(days=180)
    rows = []
    for u in top_units(db):
        if not p.can("org.read", u.id):
            continue
        fam = {u.id} | org.descendants(u.id)
        r: dict = {"unit_id": u.id, "code": u.code, "name_ar": u.name_ar, "name_en": u.name_en,
                   "independence": u.independence, "link": f"/org/{u.id}"}
        if p.can("services.read", u.id):
            closed = db.execute(select(func.count(), func.count().filter(ServiceRequest.closed_at <= ServiceRequest.due_at),
                                       func.avg(ServiceRequest.satisfaction))
                                .where(ServiceRequest.unit_id.in_(fam), ServiceRequest.created_at >= since,
                                       ServiceRequest.status.in_(("closed", "rejected")))).one()
            open_, overdue = db.execute(select(func.count(), func.count().filter(ServiceRequest.due_at < now))
                                        .where(ServiceRequest.unit_id.in_(fam),
                                               ServiceRequest.status.in_(("open", "in_progress")))).one()
            r.update({"sla": round(closed[1] / closed[0], 3) if closed[0] else None,
                      "satisfaction": round(_f(closed[2]), 2) if closed[2] else None,
                      "open_requests": open_, "overdue_requests": overdue})
        if p.can("finance.read", u.id):
            a, s = db.execute(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out), func.sum(BudgetLine.spent))
                              .where(BudgetLine.unit_id.in_(fam), BudgetLine.year == year)).one()
            r.update({"budget": _f(a), "spent": _f(s), "execution": round(_f(s) / _f(a), 3) if a else None})
        if p.can("projects.read", u.id):
            projs = db.scalars(select(Project).where(Project.unit_id.in_(fam),
                                                     Project.status.in_(("in_progress", "on_hold")))).all()
            r.update({"projects": len(projs), "delayed_projects": sum(1 for x in projs if x.schedule_gap >= 10),
                      "on_track": round(1 - sum(1 for x in projs if x.schedule_gap >= 10) / len(projs), 3) if projs else None})
        if p.can("hr.read", u.id):
            r["headcount"] = db.scalar(select(func.count()).select_from(Employee).where(
                Employee.unit_id.in_(fam), Employee.status == "active"))
        parts = [v for v in (r.get("sla"), r.get("on_track"),
                             None if r.get("execution") is None else 1 - abs(r["execution"] - _expected_execution()),
                             None if r.get("satisfaction") is None else r["satisfaction"] / 5) if v is not None]
        r["score"] = round(sum(parts) / len(parts) * 100) if parts else None
        rows.append(r)
    return sorted(rows, key=lambda x: (x["score"] is None, -(x["score"] or 0)))


def _expected_execution() -> float:
    """Share of the year elapsed – budget execution is judged against it."""
    today = date.today()
    return round((today - date(today.year, 1, 1)).days / 365, 3)


def insights(perf: list[dict], districts: dict[int, dict], dnames: dict[int, tuple[str, str]],
             finance: dict | None) -> list[dict]:
    """Deterministic, data-driven observations (the AI advisor can be asked to analyse any of them)."""
    out = []
    slas = [x["sla"] for x in perf if x.get("sla") is not None]
    if slas:
        avg = sum(slas) / len(slas)
        for x in perf:
            if x.get("sla") is not None and x["sla"] < avg - 0.12:
                out.append({"severity": "high", "link": x["link"],
                            "en": f"{x['name_en']}: service deadlines met {x['sla']:.0%} of the time vs {avg:.0%} average.",
                            "ar": f"{x['name_ar']}: الالتزام بالمدة {x['sla']:.0%} مقابل متوسط {avg:.0%}."})
    exp = _expected_execution()
    for x in perf:
        if x.get("execution") is not None and x["budget"] > 0 and x["execution"] < exp - 0.2:
            out.append({"severity": "medium", "link": f"/finance?unit={x['unit_id']}",
                        "en": f"{x['name_en']} has spent {x['execution']:.0%} of its budget with {exp:.0%} of the year gone.",
                        "ar": f"{x['name_ar']} صرفت {x['execution']:.0%} من ميزانيتها بعد مضي {exp:.0%} من السنة."})
        if x.get("delayed_projects", 0) >= 2:
            out.append({"severity": "medium", "link": f"/projects?unit={x['unit_id']}&delayed=1",
                        "en": f"{x['name_en']} has {x['delayed_projects']} delayed projects.",
                        "ar": f"لدى {x['name_ar']} {x['delayed_projects']} مشاريع متأخرة."})
    ranked = [(did, s) for did, s in districts.items() if s.get("requests_per_10k") is not None]
    if len(ranked) >= 3:
        need = sorted(ranked, key=lambda t: (-t[1]["requests_per_10k"], t[1].get("investment_per_capita", 0)))[0]
        did, s = need
        out.append({"severity": "info", "link": f"/ops?district={did}",
                    "en": f"{dnames[did][1]} has the highest open requests per 10k residents ({s['requests_per_10k']}) "
                          f"and {s.get('investment_per_capita', 0):,.0f} project investment per resident – a candidate for priority projects.",
                    "ar": f"{dnames[did][0]} الأعلى في الطلبات المفتوحة لكل 10 آلاف نسمة ({s['requests_per_10k']}) "
                          f"والاستثمار في المشاريع {s.get('investment_per_capita', 0):,.0f} للفرد – مرشح لأولوية المشاريع."})
    if finance and finance.get("revenue_planned"):
        ratio = finance["revenue_actual"] / finance["revenue_planned"]
        if ratio < _expected_execution() - 0.15:
            out.append({"severity": "medium", "link": "/finance",
                        "en": f"Revenue collection is at {ratio:.0%} of plan.", "ar": f"تحصيل الإيرادات عند {ratio:.0%} من المخطط."})
    order = {"high": 0, "medium": 1, "info": 2}
    return sorted(out, key=lambda x: order[x["severity"]])[:10]


@router.get("/executive")
def executive(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    mods = enabled_modules(db)
    year = db.scalar(select(func.max(BudgetLine.year)).where(BudgetLine.status == "active")) or date.today().year
    prof = db.scalar(select(GovernmentProfile))
    now = datetime.now(UTC)
    out: dict = {"as_of": now.isoformat(), "year": year, "sections": [],
                 "government": {"name_ar": prof.name_ar, "name_en": prof.name_en, "is_demo": prof.is_demo} if prof else None}

    perf = unit_performance(db, p, year) if p.has_any("org.read") else []
    if perf:
        out["sections"].append("performance")
        out["performance"] = perf

    finance = None
    if "finance" in mods and p.has_any("finance.read"):
        scope = p.unit_scope("finance.read")
        a, s, c = db.execute(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out), func.sum(BudgetLine.spent),
                                    func.sum(BudgetLine.committed)).where(BudgetLine.year == year,
                                                                         BudgetLine.unit_id.in_(scope))).one()
        monthly = db.execute(select(MonthlySpend.month, func.sum(MonthlySpend.amount)).join(BudgetLine)
                             .where(BudgetLine.year == year, BudgetLine.unit_id.in_(scope))
                             .group_by(MonthlySpend.month).order_by(MonthlySpend.month)).all()
        finance = {"allocated": _f(a), "spent": _f(s), "committed": _f(c),
                   "execution": round(_f(s) / _f(a), 3) if a else None, "expected_execution": _expected_execution(),
                   "monthly_spend": [{"month": m.isoformat(), "amount": _f(v)} for m, v in monthly], "link": "/finance"}
        if p.has_global("finance.read"):
            rp, ra = db.execute(select(func.sum(Revenue.planned), func.sum(Revenue.actual)).where(Revenue.year == year)).one()
            finance.update({"revenue_planned": _f(rp), "revenue_actual": _f(ra)})
        out["sections"].append("finance")
        out["finance"] = finance

    if "services" in mods and p.has_any("services.read"):
        scope = p.unit_scope("services.read")
        months = []
        for i in range(5, -1, -1):
            start = (now.replace(day=1) - timedelta(days=31 * i)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            end = (start + timedelta(days=32)).replace(day=1)
            n, ok, sat = db.execute(select(func.count(), func.count().filter(ServiceRequest.closed_at <= ServiceRequest.due_at),
                                           func.avg(ServiceRequest.satisfaction))
                                    .where(ServiceRequest.unit_id.in_(scope), ServiceRequest.created_at >= start,
                                           ServiceRequest.created_at < end,
                                           ServiceRequest.status.in_(("closed", "rejected")))).one()
            months.append({"month": start.date().isoformat(), "closed": n, "sla": round(ok / n, 3) if n else None,
                           "satisfaction": round(_f(sat), 2) if sat else None})
        open_, overdue = db.execute(select(func.count(), func.count().filter(ServiceRequest.due_at < now))
                                    .where(ServiceRequest.unit_id.in_(scope),
                                           ServiceRequest.status.in_(("open", "in_progress")))).one()
        out["sections"].append("services")
        out["services"] = {"trend": months, "open": open_, "overdue": overdue, "link": "/ops?layer=requests"}

    if "projects" in mods and p.has_any("projects.read"):
        scope = p.unit_scope("projects.read")
        projs = db.scalars(select(Project).where(Project.unit_id.in_(scope),
                                                 Project.status.in_(("planned", "in_progress", "on_hold")))).all()
        strategic = [x for x in projs if x.strategic]
        out["sections"].append("projects")
        out["projects"] = {
            "active": len(projs), "delayed": sum(1 for x in projs if x.schedule_gap >= 10),
            "planned_cost": sum(_f(x.planned_cost) for x in projs), "actual_cost": sum(_f(x.actual_cost) for x in projs),
            "strategic": [{"id": x.id, "code": x.code, "name_ar": x.name_ar, "name_en": x.name_en,
                           "progress": _f(x.progress), "planned_progress": _f(x.planned_progress),
                           "cost_variance_pct": x.cost_variance_pct, "status": x.status,
                           "link": f"/projects/{x.id}"} for x in sorted(strategic, key=lambda x: -x.schedule_gap)][:8],
            "link": "/projects"}

    if "ops" in mods and p.has_any("ops.read"):
        incidents = db.scalars(select(Incident).where(Incident.status != "resolved")
                               .order_by(Incident.severity.desc())).all()
        out["sections"].append("risks")
        out["risks"] = {"incidents": [{"id": i.id, "ref": i.ref, "title": i.title, "severity": i.severity,
                                       "status": i.status, "category": i.category, "link": f"/ops?incident={i.id}"}
                                      for i in incidents],
                        "link": "/ops"}

    approvals: list[dict] = []
    if "restructuring" in mods and p.has_direct_role("governor"):
        submitted_plans = select(RestructuringPlan).where(RestructuringPlan.status == "submitted")
        for pl in db.scalars(submitted_plans):
            approvals.append({"type": "restructuring_plan", "id": pl.id, "ref": pl.ref, "title": pl.title,
                              "since": pl.submitted_at, "link": f"/restructuring/{pl.id}"})
    if "restructuring" in mods and p.has_any("org.restructure.execute"):
        for pl in db.scalars(select(RestructuringPlan).where(RestructuringPlan.status == "approved")):
            approvals.append({"type": "plan_execution", "id": pl.id, "ref": pl.ref, "title": pl.title,
                              "since": pl.approved_at, "link": f"/restructuring/{pl.id}"})
    if "memory" in mods and (p.has_direct_role("governor") or p.has_any("legislation.enact")):
        decisions = select(Decision).where(Decision.status == "proposed")
        if p.has_direct_role("governor"):
            decisions = decisions.where(Decision.kind != "regulatory")
        else:
            decisions = decisions.where(Decision.kind == "regulatory", Decision.proposed_by != p.id)
        for d in db.scalars(decisions):
            approvals.append({"type": "decision", "id": d.id, "ref": d.ref, "title": d.title, "since": d.updated_at
                              if hasattr(d, "updated_at") else d.created_at, "link": f"/memory/decisions/{d.id}"})
    if approvals:
        out["sections"].append("approvals")
        out["approvals"] = approvals

    if "memory" in mods and p.has_any("memory.read"):
        scope = p.unit_scope("memory.read")
        dirs = db.scalars(select(Directive).where(Directive.unit_id.in_(scope))).all()
        open_dirs = [x for x in dirs if x.status in ("open", "in_progress")]
        review_due = db.scalars(select(Decision).where(Decision.status == "approved", Decision.review_date <= date.today())).all()
        out["sections"].append("directives")
        out["directives"] = {
            "open": len(open_dirs), "overdue": sum(1 for x in open_dirs if x.is_overdue),
            "done_on_time": sum(1 for x in dirs if x.status == "done" and x.completed_at and x.completed_at.date() <= x.due_date),
            "done": sum(1 for x in dirs if x.status == "done"),
            "overdue_list": [{"id": x.id, "ref": x.ref, "text": x.text, "due_date": x.due_date, "unit_id": x.unit_id,
                              "progress": x.progress, "link": "/memory/directives"}
                             for x in sorted(open_dirs, key=lambda x: x.due_date) if x.is_overdue][:8],
            "decisions_due_for_review": [{"id": d.id, "ref": d.ref, "title": d.title, "review_date": d.review_date,
                                          "link": f"/memory/decisions/{d.id}"} for d in review_due if not d.outcomes][:8],
            "link": "/memory"}
        recent = db.scalars(select(Decision).where(Decision.status.in_(("approved", "superseded")))
                            .order_by(Decision.decided_at.desc()).limit(6)).all()
        out["decisions"] = [{"id": d.id, "ref": d.ref, "title": d.title, "decided_at": d.decided_at,
                             "outcomes": [{"metric": o.metric, "assessment": o.assessment} for o in d.outcomes],
                             "link": f"/memory/decisions/{d.id}"} for d in recent]
        out["sections"].append("decisions")

    dstats: dict = {}
    dnames: dict = {}
    if "ops" in mods and p.has_any("ops.read"):
        from app.ops.models import District
        dstats = district_stats(db, p)
        dnames = {d.id: (d.name_ar, d.name_en) for d in db.scalars(select(District))}
        out["sections"].append("districts")
        out["districts"] = [{"id": did, "name_ar": dnames[did][0], "name_en": dnames[did][1], **s,
                             "link": f"/ops?district={did}"} for did, s in dstats.items()]

    out["insights"] = insights(perf, dstats, dnames, finance)
    out["sections"].append("insights")
    return out


class LayoutIn(BaseModel):
    layout: dict


@router.get("/layout")
def get_layout(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    pref = db.get(DashboardPref, p.id)
    return pref.layout if pref else {}


@router.put("/layout")
def put_layout(body: LayoutIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    pref = db.get(DashboardPref, p.id) or DashboardPref(user_id=p.id)
    pref.layout = body.layout
    db.add(pref)
    db.commit()
    return pref.layout


__all__ = ["Decimal"]
