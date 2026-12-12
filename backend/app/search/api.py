"""Unified search: one box, every module the user may see. Each source applies its own permission filter."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.core.deps import current_principal, enabled_modules, require
from app.db import get_db, jsonable
from app.search import semantic

router = APIRouter(prefix="/api/search", tags=["search"])
LIMIT = 6


@router.get("")
def search(q: str = Query(..., min_length=2, max_length=200), db: Session = Depends(get_db),
           p: Principal = Depends(current_principal)):
    mods = enabled_modules(db)
    like = f"%{q}%"
    groups: list[dict] = []

    def add(kind: str, items: list[dict]) -> None:
        if items:
            groups.append({"kind": kind, "items": items[:LIMIT]})

    if p.has_any("org.read"):
        from app.org.models import OrgUnit
        scope = p.unit_scope("org.read")
        add("units", [{"id": u.id, "title": f"{u.name_ar} / {u.name_en}", "sub": u.code, "link": f"/org/{u.id}"}
                      for u in db.scalars(select(OrgUnit).where(or_(OrgUnit.name_ar.ilike(like), OrgUnit.name_en.ilike(like),
                                                                    OrgUnit.code.ilike(like))).limit(30)) if u.id in scope])
    if "projects" in mods and p.has_any("projects.read"):
        from app.projects.models import Project
        scope = p.unit_scope("projects.read")
        add("projects", [{"id": x.id, "title": f"{x.name_ar} / {x.name_en}", "sub": x.code, "link": f"/projects/{x.id}"}
                         for x in db.scalars(select(Project).where(or_(Project.name_ar.ilike(like), Project.name_en.ilike(like),
                                                                       Project.code.ilike(like))).limit(30)) if x.unit_id in scope])
    if "memory" in mods and p.has_any("memory.read"):
        from app.memory.service import search as msearch
        add("memory", [{"id": r["id"], "title": r["title"], "sub": f"{r['type']} {r.get('ref') or ''}".strip(),
                        "link": f"/memory?decision={r['id']}" if r["type"] == "decision" else "/memory"} for r in msearch(db, q, 12)])
    if "workflow" in mods and p.has_any("workflow.read"):
        from app.workflow.models import Case
        scope = p.unit_scope("workflow.read")
        add("cases", [{"id": c.id, "title": f"{c.ref} — {c.applicant_name}", "sub": c.snapshot.get("name_en"), "link": f"/cases/{c.id}"}
                      for c in db.scalars(select(Case).where(Case.assigned_unit_id.in_(scope),
                                                             or_(Case.ref.ilike(like), Case.applicant_name.ilike(like))).limit(LIMIT))])
    if "procurement" in mods and p.has_any("procurement.read"):
        from app.procurement.models import Contract, Vendor
        scope = p.unit_scope("procurement.read")
        add("contracts", [{"id": c.id, "title": c.title, "sub": c.ref, "link": f"/procurement?contract={c.id}"}
                          for c in db.scalars(select(Contract).where(Contract.unit_id.in_(scope),
                                                                     or_(Contract.title.ilike(like), Contract.ref.ilike(like))).limit(LIMIT))])
        add("vendors", [{"id": v.id, "title": f"{v.name_ar} / {v.name_en}", "sub": v.registration_no, "link": "/procurement?tab=vendors"}
                        for v in db.scalars(select(Vendor).where(or_(Vendor.name_ar.ilike(like), Vendor.name_en.ilike(like),
                                                                     Vendor.registration_no.ilike(like))).limit(LIMIT))])
    if "hr" in mods and p.has_any("hr.read"):
        from app.hr.models import Employee
        scope = p.unit_scope("hr.read")
        add("employees", [{"id": e.id, "title": e.full_name, "sub": e.employee_no, "link": f"/hr?employee={e.id}"}
                          for e in db.scalars(select(Employee).where(Employee.unit_id.in_(scope),
                                                                     or_(Employee.full_name.ilike(like), Employee.employee_no.ilike(like))).limit(LIMIT))])
    if "companies" in mods and p.has_any("companies.read"):
        from app.companies.models import Company
        add("companies", [{"id": c.id, "title": f"{c.name_ar} / {c.name_en}", "sub": c.relationship, "link": "/companies"}
                          for c in db.scalars(select(Company).where(or_(Company.name_ar.ilike(like), Company.name_en.ilike(like))).limit(LIMIT))])
    if "judiciary" in mods:
        from app.judiciary.models import Regulation
        add("regulations", [{"id": r.id, "title": f"{r.title_ar} / {r.title_en}", "sub": r.ref, "link": "/legislation"}
                            for r in db.scalars(select(Regulation).where(Regulation.status == "enacted",
                                                                         or_(Regulation.title_ar.ilike(like), Regulation.title_en.ilike(like),
                                                                             Regulation.body.ilike(like))).limit(LIMIT))])
    related = semantic.search(db, p, q, 5)
    return jsonable({"q": q, "groups": groups, "related": related})


@router.get("/semantic")
def semantic_search(q: str = Query(..., min_length=2, max_length=500), k: int = Query(8, le=30), db: Session = Depends(get_db),
                    p: Principal = Depends(current_principal)):
    return semantic.search(db, p, q, k)


@router.post("/reindex")
def reindex(db: Session = Depends(get_db), p: Principal = Depends(require("admin.settings"))):
    return semantic.reindex(db)
