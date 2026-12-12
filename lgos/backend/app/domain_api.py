"""Read APIs for the supporting domains (HR, finance, services, projects, companies).

Phase 1 provides the data these modules contribute to the command center, simulator, memory and
restructuring engine. Full operational screens (payroll, procurement, permit workflows) are later phases.
Every list is filtered by the caller's org/district scope; salaries need hr.sensitive.read.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.companies.models import Company, CompanyFinancials
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db
from app.finance.models import BudgetLine, MonthlySpend, Revenue
from app.hr.models import Employee, EmploymentHistory, Position
from app.ops.models import ServiceRequest, ServiceType
from app.org.models import OrgUnit
from app.projects.models import Project

hr = APIRouter(prefix="/api/hr", tags=["hr"], dependencies=[Depends(require_module("hr"))])
finance = APIRouter(prefix="/api/finance", tags=["finance"], dependencies=[Depends(require_module("finance"))])
services = APIRouter(prefix="/api/services", tags=["services"], dependencies=[Depends(require_module("services"))])
projects = APIRouter(prefix="/api/projects", tags=["projects"], dependencies=[Depends(require_module("projects"))])
companies = APIRouter(prefix="/api/companies", tags=["companies"], dependencies=[Depends(require_module("companies"))])


def money(v) -> str:
    return str((v or Decimal(0)).quantize(Decimal("0.01")))


# ---------------------------------------------------------------- HR
@hr.get("/employees")
def employees(unit_id: int | None = None, p: Principal = Depends(require("hr.read")), db: Session = Depends(get_db)):
    scope = p.unit_scope("hr.read")
    stmt = select(Employee).where(Employee.unit_id.in_(scope)).order_by(Employee.full_name)
    if unit_id:
        if unit_id not in scope:
            raise forbid()
        stmt = stmt.where(Employee.unit_id == unit_id)
    sensitive = set(p.unit_scope("hr.sensitive.read"))
    positions = {x.id: x for x in db.scalars(select(Position))}
    out = []
    for e in db.scalars(stmt.limit(2000)):
        pos = positions.get(e.position_id)
        out.append({"id": e.id, "employee_no": e.employee_no, "full_name": e.full_name, "unit_id": e.unit_id,
                    "position_id": e.position_id, "title_en": pos.title_en if pos else None,
                    "title_ar": pos.title_ar if pos else None, "status": e.status, "hire_date": e.hire_date,
                    "monthly_salary": money(e.monthly_salary) if e.unit_id in sensitive else None})
    return out


@hr.get("/employees/{employee_id}/history")
def employee_history(employee_id: int, p: Principal = Depends(require("hr.read")), db: Session = Depends(get_db)):
    e = db.get(Employee, employee_id)
    if e is None:
        raise HTTPException(404, "Employee not found")
    if not p.can("hr.read", e.unit_id):
        raise forbid()
    return [{"at": h.at, "from_unit_id": h.from_unit_id, "to_unit_id": h.to_unit_id, "to_company_id": h.to_company_id,
             "reason": h.reason, "plan_id": h.plan_id}
            for h in db.scalars(select(EmploymentHistory).where(EmploymentHistory.employee_id == employee_id)
                                .order_by(EmploymentHistory.at))]


@hr.get("/summary")
def hr_summary(p: Principal = Depends(require("hr.read")), db: Session = Depends(get_db)):
    scope = p.unit_scope("hr.read")
    rows = db.execute(select(Employee.unit_id, func.count(), func.sum(Employee.monthly_salary))
                      .where(Employee.status == "active", Employee.unit_id.in_(scope)).group_by(Employee.unit_id)).all()
    sensitive = p.unit_scope("hr.sensitive.read")
    mgmt = dict(db.execute(select(Position.unit_id, func.count()).where(
        Position.is_management.is_(True), Position.status == "filled", Position.unit_id.in_(scope))
        .group_by(Position.unit_id)).all())
    return [{"unit_id": u, "headcount": n, "management_positions": mgmt.get(u, 0),
             "monthly_payroll": money(s) if u in sensitive else None} for u, n, s in rows]


# ---------------------------------------------------------------- finance
@finance.get("/summary")
def finance_summary(year: int | None = None, p: Principal = Depends(require("finance.read")),
                    db: Session = Depends(get_db)):
    year = year or db.scalar(select(func.max(BudgetLine.year)))
    scope = p.unit_scope("finance.read")
    base = (BudgetLine.year == year, BudgetLine.unit_id.in_(scope))
    alloc = BudgetLine.allocated - BudgetLine.transferred_out
    by_cat = db.execute(select(BudgetLine.category, func.sum(alloc), func.sum(BudgetLine.spent),
                               func.sum(BudgetLine.committed)).where(*base).group_by(BudgetLine.category)).all()
    by_unit = db.execute(select(BudgetLine.unit_id, func.sum(alloc), func.sum(BudgetLine.spent))
                         .where(*base).group_by(BudgetLine.unit_id)).all()
    rev = db.execute(select(Revenue.source, func.sum(Revenue.planned), func.sum(Revenue.actual))
                     .where(Revenue.year == year).group_by(Revenue.source)).all() if p.has_global("finance.read") else []
    monthly = db.execute(select(MonthlySpend.month, func.sum(MonthlySpend.amount)).join(BudgetLine)
                         .where(*base).group_by(MonthlySpend.month).order_by(MonthlySpend.month)).all()
    total_alloc = sum((r[1] or 0) for r in by_cat)
    total_spent = sum((r[2] or 0) for r in by_cat)
    return {"year": year, "allocated": money(total_alloc), "spent": money(total_spent),
            "execution_rate": round(float(total_spent / total_alloc), 4) if total_alloc else None,
            "by_category": [{"category": c, "allocated": money(a), "spent": money(s), "committed": money(cm)}
                            for c, a, s, cm in by_cat],
            "by_unit": [{"unit_id": u, "allocated": money(a), "spent": money(s),
                         "execution_rate": round(float(s / a), 4) if a else None} for u, a, s in by_unit],
            "revenues": [{"source": s, "planned": money(pl), "actual": money(ac)} for s, pl, ac in rev],
            "monthly_spend": [{"month": m.isoformat(), "amount": money(a)} for m, a in monthly],
            "units_in_scope": len(scope),
            "excluded_independent_units": sum(1 for u in p.org.all_ids() if u not in scope and p.org.protection(u)),
            "source": {"table": "budget_lines", "year": year,
                       "note": "allocated = allocated − transferred_out (restructuring-safe). Budgets of independent "
                               "judicial/oversight bodies appear only to users whose access covers them."}}


@finance.get("/lines/{line_id}/lineage")
def lineage(line_id: int, p: Principal = Depends(require("finance.read")), db: Session = Depends(get_db)):
    """Where did this money come from? Follows source_line_id back through every restructuring."""
    chain = []
    line = db.get(BudgetLine, line_id)
    if line is None:
        raise HTTPException(404, "Budget line not found")
    if not p.can("finance.read", line.unit_id):
        raise forbid()
    seen = set()
    while line is not None and line.id not in seen:
        seen.add(line.id)
        u = db.get(OrgUnit, line.unit_id)
        chain.append({"line_id": line.id, "year": line.year, "unit": u.code, "unit_name_en": u.name_en,
                      "unit_name_ar": u.name_ar, "category": line.category, "allocated": money(line.allocated),
                      "transferred_out": money(line.transferred_out), "spent": money(line.spent),
                      "status": line.status, "plan_id": line.plan_id, "closed_reason": line.closed_reason})
        line = db.get(BudgetLine, line.source_line_id) if line.source_line_id else None
    return chain


# ---------------------------------------------------------------- services
@services.get("/stats")
def service_stats(days: int = Query(90, ge=1, le=730), p: Principal = Depends(require("services.read")),
                  db: Session = Depends(get_db)):
    scope = p.unit_scope("services.read")
    since = datetime.now(UTC) - timedelta(days=days)
    rows = db.execute(select(ServiceRequest.unit_id, ServiceRequest.type_id, ServiceRequest.status,
                             ServiceRequest.due_at, ServiceRequest.closed_at, ServiceRequest.satisfaction,
                             ServiceRequest.kind)
                      .where(ServiceRequest.unit_id.in_(scope), ServiceRequest.created_at >= since)).all()
    types = {t.id: t for t in db.scalars(select(ServiceType))}
    agg: dict[int, dict] = {}
    now = datetime.now(UTC)
    for unit_id, type_id, status, due, closed, sat, kind in rows:
        a = agg.setdefault(type_id, {"type_id": type_id, "type_key": types[type_id].key,
                                     "name_ar": types[type_id].name_ar, "name_en": types[type_id].name_en,
                                     "unit_id": unit_id, "total": 0, "open": 0, "closed": 0, "on_time": 0,
                                     "overdue_open": 0, "sat_sum": 0, "sat_n": 0, "complaints": 0})
        a["total"] += 1
        a["complaints"] += kind == "complaint"
        if status in ("closed", "rejected"):
            a["closed"] += 1
            a["on_time"] += bool(closed and closed <= due)
        else:
            a["open"] += 1
            a["overdue_open"] += due < now
        if sat:
            a["sat_sum"] += sat
            a["sat_n"] += 1
    out = []
    for a in agg.values():
        a["sla_compliance"] = round(a["on_time"] / a["closed"], 4) if a["closed"] else None
        a["satisfaction"] = round(a["sat_sum"] / a["sat_n"], 2) if a["sat_n"] else None
        del a["sat_sum"], a["sat_n"]
        out.append(a)
    return {"days": days, "types": sorted(out, key=lambda x: -x["total"]),
            "source": {"table": "service_requests", "window_days": days}}


@services.get("/requests")
def list_requests(status: str | None = None, unit_id: int | None = None, district_id: int | None = None,
                  limit: int = Query(200, le=1000), p: Principal = Depends(require("services.read")),
                  db: Session = Depends(get_db)):
    scope = p.unit_scope("services.read")
    stmt = select(ServiceRequest).where(ServiceRequest.unit_id.in_(scope)).order_by(ServiceRequest.created_at.desc())
    ds = p.district_scope("services.read")
    if ds is not None:
        stmt = stmt.where(ServiceRequest.district_id.in_(ds))
    for col, val in ((ServiceRequest.status, status), (ServiceRequest.unit_id, unit_id),
                     (ServiceRequest.district_id, district_id)):
        if val is not None:
            stmt = stmt.where(col == val)
    return [{"id": r.id, "ref": r.ref, "type_id": r.type_id, "kind": r.kind, "status": r.status,
             "priority": r.priority, "unit_id": r.unit_id, "district_id": r.district_id, "created_at": r.created_at,
             "due_at": r.due_at, "closed_at": r.closed_at, "description": r.description}
            for r in db.scalars(stmt.limit(limit))]


# ---------------------------------------------------------------- projects
def project_out(x: Project) -> dict:
    return {"id": x.id, "code": x.code, "name_ar": x.name_ar, "name_en": x.name_en, "unit_id": x.unit_id,
            "district_id": x.district_id, "sector": x.sector, "planned_cost": money(x.planned_cost),
            "actual_cost": money(x.actual_cost), "remaining_commitment": money(x.remaining_commitment),
            "planned_start": x.planned_start, "planned_end": x.planned_end, "forecast_end": x.forecast_end,
            "progress": float(x.progress), "planned_progress": float(x.planned_progress),
            "schedule_gap": round(x.schedule_gap, 1), "cost_variance_pct": x.cost_variance_pct,
            "delay_days": (x.forecast_end - x.planned_end).days if x.forecast_end else 0,
            "status": x.status, "strategic": x.strategic, "priority_score": x.priority_score,
            "contractor_company_id": x.contractor_company_id, "risk_notes": x.risk_notes}


@projects.get("")
def list_projects(status: str | None = None, delayed_only: bool = False, unit_id: int | None = None,
                  p: Principal = Depends(require("projects.read")), db: Session = Depends(get_db)):
    scope = p.unit_scope("projects.read")
    stmt = select(Project).where(Project.unit_id.in_(scope)).order_by(Project.priority_score.desc())
    if status:
        stmt = stmt.where(Project.status == status)
    if unit_id:
        stmt = stmt.where(Project.unit_id == unit_id)
    rows = [project_out(x) for x in db.scalars(stmt)]
    if delayed_only:
        rows = [r for r in rows if r["schedule_gap"] >= 10 or r["delay_days"] > 30]
    return rows


@projects.get("/{project_id}")
def get_project(project_id: int, p: Principal = Depends(require("projects.read")), db: Session = Depends(get_db)):
    x = db.get(Project, project_id)
    if x is None:
        raise HTTPException(404, "Project not found")
    if not p.can("projects.read", x.unit_id):
        raise forbid()
    return project_out(x)


# ---------------------------------------------------------------- companies
def company_out(c: Company, fin: list[CompanyFinancials]) -> dict:
    return {"id": c.id, "name_ar": c.name_ar, "name_en": c.name_en, "relationship": c.relationship,
            "legal_form": c.legal_form, "activity": c.activity, "ownership_pct": float(c.ownership_pct),
            "capital": money(c.capital), "parent_company_id": c.parent_company_id, "origin_unit_id": c.origin_unit_id,
            "supervising_unit_id": c.supervising_unit_id, "status": c.status, "founded_on": c.founded_on,
            "board": c.board,
            "financials": [{"year": f.year, "revenue": money(f.revenue), "expenses": money(f.expenses),
                            "profit": money(f.profit), "government_payments": money(f.government_payments),
                            "employees": f.employees} for f in sorted(fin, key=lambda f: f.year)]}


@companies.get("")
def list_companies(p: Principal = Depends(require("companies.read")), db: Session = Depends(get_db)):
    fin: dict[int, list] = {}
    for f in db.scalars(select(CompanyFinancials)):
        fin.setdefault(f.company_id, []).append(f)
    out = []
    for c in db.scalars(select(Company).order_by(Company.name_en)):
        if c.supervising_unit_id and not p.can("companies.read", c.supervising_unit_id) and not p.has_global("companies.read"):
            continue
        out.append(company_out(c, fin.get(c.id, [])))
    return out
