"""Organisation API: the structure (three relationship views), unit profiles, structural history."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import current_principal, forbid, require
from app.db import get_db
from app.finance.models import BudgetLine
from app.hr.models import Employee, Position
from app.ops.models import ServiceRequest
from app.org.models import OrgUnit, OrgUnitHistory, OrgUnitType
from app.projects.models import Project

router = APIRouter(prefix="/api/org", tags=["org"])


def unit_out(u: OrgUnit, types: dict[str, OrgUnitType] | None = None) -> dict:
    t = types.get(u.type_key) if types else None
    return {"id": u.id, "code": u.code, "name_ar": u.name_ar, "name_en": u.name_en, "type_key": u.type_key,
            "type_kind": t.kind if t else None, "type_name_ar": t.name_ar if t else None,
            "type_name_en": t.name_en if t else None,
            "admin_parent_id": u.admin_parent_id, "financial_parent_id": u.financial_parent_id,
            "oversight_parent_id": u.oversight_parent_id, "independence": u.independence, "status": u.status,
            "mandate": u.mandate, "successor_unit_id": u.successor_unit_id,
            "successor_company_id": u.successor_company_id, "established_on": u.established_on,
            "dissolved_on": u.dissolved_on}


@router.get("/units")
def list_units(include_archived: bool = False, p: Principal = Depends(require("org.read")),
               db: Session = Depends(get_db)):
    """Flat list; the client builds the tree for whichever relationship it shows (admin/financial/oversight)."""
    allowed = p.unit_scope("org.read")
    types = {t.key: t for t in db.scalars(select(OrgUnitType))}
    stmt = select(OrgUnit).order_by(OrgUnit.code)
    if not include_archived:
        stmt = stmt.where(OrgUnit.status != "archived")
    everyone = p.has_global("org.read")
    units = [u for u in db.scalars(stmt) if u.id in allowed or everyone]
    stats = _unit_stats(db, [u.id for u in units if u.id in allowed])
    # Independent bodies outside the caller's coverage appear in the structure by name only (no internal figures).
    return [{**unit_out(u, types), **stats.get(u.id, {}), "restricted": u.id not in allowed} for u in units]


def _unit_stats(db: Session, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    out: dict[int, dict] = {i: {"employees": 0, "budget": "0", "open_requests": 0, "projects": 0} for i in ids}
    for uid, n in db.execute(select(Employee.unit_id, func.count()).where(
            Employee.unit_id.in_(ids), Employee.status == "active").group_by(Employee.unit_id)):
        out[uid]["employees"] = n
    year = db.scalar(select(func.max(BudgetLine.year)).where(BudgetLine.status == "active"))
    for uid, amt in db.execute(select(BudgetLine.unit_id, func.sum(BudgetLine.allocated - BudgetLine.transferred_out))
                               .where(BudgetLine.unit_id.in_(ids), BudgetLine.status == "active",
                                      BudgetLine.year == year).group_by(BudgetLine.unit_id)):
        out[uid]["budget"] = str(amt or Decimal(0))
    for uid, n in db.execute(select(ServiceRequest.unit_id, func.count()).where(
            ServiceRequest.unit_id.in_(ids), ServiceRequest.status.in_(("open", "in_progress")))
            .group_by(ServiceRequest.unit_id)):
        out[uid]["open_requests"] = n
    for uid, n in db.execute(select(Project.unit_id, func.count()).where(
            Project.unit_id.in_(ids), Project.status.in_(("planned", "in_progress", "on_hold")))
            .group_by(Project.unit_id)):
        out[uid]["projects"] = n
    return out


@router.get("/units/{unit_id}")
def unit_detail(unit_id: int, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    u = db.get(OrgUnit, unit_id)
    if u is None:
        raise HTTPException(404, "Unit not found")
    if not p.can("org.read", unit_id):
        raise forbid()
    types = {t.key: t for t in db.scalars(select(OrgUnitType))}
    d = unit_out(u, types) | _unit_stats(db, [u.id]).get(u.id, {})
    names = {x.id: (x.code, x.name_ar, x.name_en) for x in db.scalars(select(OrgUnit))}
    for rel in ("admin_parent_id", "financial_parent_id", "oversight_parent_id", "successor_unit_id"):
        pid = getattr(u, rel)
        d[rel.replace("_id", "")] = None if pid is None else {"id": pid, "code": names[pid][0],
                                                             "name_ar": names[pid][1], "name_en": names[pid][2]}
    d["children"] = [unit_out(c, types) for c in db.scalars(select(OrgUnit).where(
        OrgUnit.admin_parent_id == u.id, OrgUnit.status != "archived").order_by(OrgUnit.code))]
    if p.can("hr.read", unit_id):
        d["positions"] = [{"id": x.id, "title_ar": x.title_ar, "title_en": x.title_en, "grade": x.grade,
                           "is_management": x.is_management, "is_head": x.is_head, "status": x.status}
                          for x in db.scalars(select(Position).where(Position.unit_id == u.id,
                                                                     Position.status != "abolished"))]
    if p.can("finance.read", unit_id):
        d["budget_lines"] = [{"id": b.id, "year": b.year, "category": b.category, "allocated": str(b.allocated),
                              "transferred_out": str(b.transferred_out), "spent": str(b.spent),
                              "committed": str(b.committed), "status": b.status, "source_line_id": b.source_line_id}
                             for b in db.scalars(select(BudgetLine).where(BudgetLine.unit_id == u.id)
                                                 .order_by(BudgetLine.year.desc(), BudgetLine.category))]
    return d


@router.get("/units/{unit_id}/history")
def unit_history(unit_id: int, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    if not p.can("org.read", unit_id):
        raise forbid()
    return [{"id": h.id, "change_type": h.change_type, "before": h.before, "after": h.after, "plan_id": h.plan_id,
             "actor_id": h.actor_id, "approved_by": h.approved_by, "justification": h.justification, "at": h.at}
            for h in db.scalars(select(OrgUnitHistory).where(OrgUnitHistory.unit_id == unit_id)
                                .order_by(OrgUnitHistory.at.desc()))]


@router.get("/history")
def structure_history(limit: int = 200, p: Principal = Depends(require("org.read")), db: Session = Depends(get_db)):
    """All structural changes, newest first – the structure's own memory."""
    allowed = p.unit_scope("org.read") if not p.has_global("org.read") else None
    rows = db.scalars(select(OrgUnitHistory).order_by(OrgUnitHistory.at.desc()).limit(limit)).all()
    units = {u.id: u for u in db.scalars(select(OrgUnit))}
    return [{"id": h.id, "unit_id": h.unit_id, "unit_code": units[h.unit_id].code,
             "unit_name_ar": units[h.unit_id].name_ar, "unit_name_en": units[h.unit_id].name_en,
             "change_type": h.change_type, "plan_id": h.plan_id, "actor_id": h.actor_id,
             "justification": h.justification, "at": h.at}
            for h in rows if allowed is None or h.unit_id in allowed]


class MandateIn(BaseModel):
    mandate: str


@router.put("/units/{unit_id}/mandate")
def set_mandate(unit_id: int, body: MandateIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Editing a unit's mandate text is not structural; it is still audited and kept in history."""
    u = db.get(OrgUnit, unit_id)
    if u is None:
        raise HTTPException(404, "Unit not found")
    if not p.can("org.restructure.draft", unit_id):
        raise forbid()
    before = {"mandate": u.mandate}
    u.mandate = body.mandate
    db.add(OrgUnitHistory(unit_id=u.id, change_type="mandate", before=before, after={"mandate": u.mandate},
                          actor_id=p.id))
    audit.record(db, actor=p, action="org.mandate", entity_type="org_unit", entity_id=u.id,
                 summary=f"Mandate of {u.code} updated")
    db.commit()
    return unit_out(u)
