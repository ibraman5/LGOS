"""Company operations: privatization, renationalization, capital changes, mergers; boards; integrity flags.

Every ownership change is proposed, approved by a different official (who must not have a declared interest
in the company), and executed atomically. Execution writes an approved decision into institutional memory,
so the reasoning survives changes of administration.
"""

from __future__ import annotations

import secrets
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.companies.models import BoardMember, Company, OwnershipEvent
from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, utcnow
from app.hr.models import Employee
from app.memory.models import Decision
from app.oversight.api import active_interest
from app.oversight.models import InterestDeclaration
from app.procurement.models import Asset, Contract, Vendor

router = APIRouter(prefix="/api/companies", tags=["company operations"], dependencies=[Depends(require_module("companies"))])
KINDS = ("privatization", "renationalization", "capital_change", "merger")


def _company(db: Session, p: Principal, cid: int, perm: str) -> Company:
    c = db.get(Company, cid)
    if c is None:
        raise HTTPException(404, "Company not found")
    ok = p.has_global(perm) or (c.supervising_unit_id is not None and p.can(perm, unit_id=c.supervising_unit_id))
    if not ok:
        raise forbid()
    return c


def event_out(e: OwnershipEvent) -> dict:
    return {k: getattr(e, k) for k in ("id", "ref", "company_id", "kind", "target_company_id", "counterparty", "rationale", "status",
                                       "proposed_by", "approved_by", "executed_at", "decision_id", "created_at")} | {
        "share_before": str(e.share_before), "share_after": str(e.share_after), "proceeds": str(e.proceeds),
        "capital_after": str(e.capital_after) if e.capital_after is not None else None}


@router.get("/ownership-events")
def events(db: Session = Depends(get_db), p: Principal = Depends(require("companies.read"))):
    return [event_out(e) for e in db.scalars(select(OwnershipEvent).order_by(OwnershipEvent.created_at.desc()))]


class EventIn(BaseModel):
    company_id: int
    kind: str
    share_after: Decimal = Field(..., ge=0, le=100)
    capital_after: Decimal | None = Field(None, ge=0)
    proceeds: Decimal = Decimal(0)
    counterparty: str | None = None
    target_company_id: int | None = None
    rationale: str = Field(..., min_length=20)


@router.post("/ownership-events", status_code=201)
def propose(body: EventIn, db: Session = Depends(get_db), p: Principal = Depends(require("companies.ownership.propose"))):
    c = _company(db, p, body.company_id, "companies.ownership.propose")
    if body.kind not in KINDS:
        raise HTTPException(422, f"kind must be one of {KINDS}")
    if c.status not in ("active", "in_formation"):
        raise HTTPException(409, f"Company is {c.status}.")
    if body.kind == "privatization" and body.share_after >= c.ownership_pct:
        raise HTTPException(422, "Privatization must reduce the government's share.")
    if body.kind == "renationalization" and body.share_after <= c.ownership_pct:
        raise HTTPException(422, "Renationalization must increase the government's share.")
    if body.kind == "merger":
        t = db.get(Company, body.target_company_id or 0)
        if t is None or t.id == c.id or t.status != "active":
            raise HTTPException(422, "A merger needs an active target company to absorb this one.")
    if db.scalar(select(OwnershipEvent.id).where(OwnershipEvent.company_id == c.id, OwnershipEvent.status.in_(("proposed", "approved")))):
        raise HTTPException(409, "This company already has a pending ownership change.")
    e = OwnershipEvent(ref=f"OWN-{utcnow():%Y}-{secrets.token_hex(2).upper()}", company_id=c.id, kind=body.kind,
                       target_company_id=body.target_company_id, share_before=c.ownership_pct, share_after=body.share_after,
                       capital_after=body.capital_after, proceeds=body.proceeds, counterparty=body.counterparty,
                       rationale=body.rationale, proposed_by=p.id)
    db.add(e)
    db.flush()
    audit.record(db, actor=p, action="company.ownership_propose", entity_type="company", entity_id=c.id,
                 summary=f"{e.ref}: {e.kind} of {c.name_en} {e.share_before}% -> {e.share_after}%", ip=p.ip)
    db.commit()
    return event_out(e)


class DecideIn(BaseModel):
    approve: bool
    note: str = Field(..., min_length=5)


@router.post("/ownership-events/{eid}/decide")
def decide(eid: int, body: DecideIn, db: Session = Depends(get_db), p: Principal = Depends(require("companies.ownership.approve"))):
    e = db.get(OwnershipEvent, eid)
    if e is None:
        raise HTTPException(404, "Not found")
    if not p.has_direct_role("governor"):
        raise forbid("Only the Governor may approve ownership changes.")
    c = _company(db, p, e.company_id, "companies.ownership.approve")
    if e.status != "proposed":
        raise HTTPException(409, f"Change is {e.status}.")
    if e.proposed_by == p.id and not body.approve:
        raise forbid("Separation of duties: the proposer cannot approve.")
    if active_interest(db, p.id, company_id=c.id) or (e.target_company_id and active_interest(db, p.id, company_id=e.target_company_id)):
        raise forbid("Conflict of interest: you declared an interest in a company involved. Recuse yourself.")
    e.status = "approved" if body.approve else "rejected"
    e.approved_by = p.id
    audit.record(db, actor=p, action=f"company.ownership_{e.status}", entity_type="company", entity_id=c.id,
                 summary=f"{e.ref} {e.status}", justification=body.note, approved_by=p.id if body.approve else None, ip=p.ip)
    db.commit()
    return event_out(e)


@router.post("/ownership-events/{eid}/execute")
def execute(eid: int, db: Session = Depends(get_db), p: Principal = Depends(require("companies.ownership.propose", "companies.ownership.approve"))):
    e = db.get(OwnershipEvent, eid)
    if e is None:
        raise HTTPException(404, "Not found")
    c = _company(db, p, e.company_id, "companies.ownership.propose") if p.has_any("companies.ownership.propose") \
        else _company(db, p, e.company_id, "companies.ownership.approve")
    if e.status != "approved":
        raise HTTPException(409, "Only approved changes can be executed.")
    effects: dict = {"company": c.name_en}
    c.ownership_pct = e.share_after
    if e.capital_after is not None:
        c.capital = e.capital_after
    if e.kind == "privatization":
        if e.share_after == 0:
            c.status, c.relationship = "divested", "contractor"
        elif e.share_after < 50:
            c.relationship = "joint"
    elif e.kind == "renationalization" and e.share_after >= 100:
        c.relationship = "wholly_owned"
    elif e.kind == "merger":
        t = db.get(Company, e.target_company_id)
        moved = db.execute(update(Employee).where(Employee.employer_company_id == c.id)
                           .values(employer_company_id=t.id).execution_options(synchronize_session=False)).rowcount
        assets = db.execute(update(Asset).where(Asset.company_id == c.id).values(company_id=t.id)
                            .execution_options(synchronize_session=False)).rowcount
        vendors = db.execute(update(Vendor).where(Vendor.company_id == c.id).values(company_id=t.id)
                             .execution_options(synchronize_session=False)).rowcount
        t.capital = (t.capital or 0) + (c.capital or 0)
        c.status, c.parent_company_id = "dissolved", t.id
        effects.update({"absorbed_into": t.name_en, "employees_moved": moved, "assets_moved": assets, "vendor_links_moved": vendors})
    e.status, e.executed_at = "executed", utcnow()
    n = (db.scalar(select(func.count()).select_from(Decision)) or 0) + 1
    d = Decision(ref=f"DEC-{date.today().year}-{n:04d}", title=f"{e.kind.replace('_', ' ').title()}: {c.name_en}",
                 kind="financial", context=f"Ownership change {e.ref} for {c.name_ar} / {c.name_en}.",
                 decision_text=f"Government share {e.share_before}% -> {e.share_after}%"
                               + (f"; proceeds {e.proceeds}" if e.proceeds else "") + (f"; counterparty {e.counterparty}" if e.counterparty else ""),
                 rationale=e.rationale, status="approved", proposed_by=e.proposed_by, approved_by=e.approved_by,
                 decided_at=utcnow(), source="companies", tags=["companies", e.kind],
                 expected_outcomes=[{"metric": "government share", "baseline": str(e.share_before), "target": str(e.share_after)}])
    db.add(d)
    db.flush()
    e.decision_id = d.id
    audit.record(db, actor=p, action="company.ownership_execute", entity_type="company", entity_id=c.id,
                 summary=f"{e.ref} executed", data=effects, ip=p.ip)
    db.commit()
    return event_out(e) | {"effects": effects, "decision_ref": d.ref}


# ---------------------------------------------------------------- boards & integrity
@router.get("/{cid}/board")
def board(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("companies.read"))):
    _company(db, p, cid, "companies.read")
    return [{"id": b.id, "full_name": b.full_name, "user_id": b.user_id, "role": b.role, "since": b.since, "until": b.until}
            for b in db.scalars(select(BoardMember).where(BoardMember.company_id == cid).order_by(BoardMember.role))]


class BoardIn(BaseModel):
    full_name: str = Field(..., min_length=3)
    user_id: int | None = None
    role: str = Field("member", pattern="^(chair|member|independent)$")
    since: date | None = None


@router.post("/{cid}/board", status_code=201)
def add_board(cid: int, body: BoardIn, db: Session = Depends(get_db), p: Principal = Depends(require("companies.manage"))):
    c = _company(db, p, cid, "companies.manage")
    b = BoardMember(company_id=c.id, **body.model_dump())
    db.add(b)
    db.flush()
    audit.record(db, actor=p, action="company.board_add", entity_type="company", entity_id=c.id,
                 summary=f"Board member added to {c.name_en}", ip=p.ip)
    db.commit()
    return {"id": b.id}


@router.get("/integrity/flags")
def integrity_flags(db: Session = Depends(get_db), p: Principal = Depends(require("companies.read"))):
    """Potential conflicts: board members (linked to staff accounts) who declared an interest in a vendor that holds
    an active government contract, or in another company the government owns."""
    flags = []
    members = db.execute(select(BoardMember, Company).join(Company, Company.id == BoardMember.company_id)
                         .where(BoardMember.user_id.is_not(None), BoardMember.until.is_(None))).all()
    for b, c in members:
        for d in db.scalars(select(InterestDeclaration).where(InterestDeclaration.user_id == b.user_id,
                                                               InterestDeclaration.ended_on.is_(None))):
            if d.vendor_id:
                n = db.scalar(select(func.count()).select_from(Contract).where(Contract.vendor_id == d.vendor_id,
                                                                                Contract.status == "active")) or 0
                if n:
                    v = db.get(Vendor, d.vendor_id)
                    flags.append({"company": c.name_en, "company_id": c.id, "board_member": b.full_name, "kind": "vendor_interest",
                                  "detail": f"declared {d.nature} interest in vendor {v.name_en} holding {n} active contract(s)"})
            if d.company_id and d.company_id != c.id:
                other = db.get(Company, d.company_id)
                flags.append({"company": c.name_en, "company_id": c.id, "board_member": b.full_name, "kind": "company_interest",
                              "detail": f"declared {d.nature} interest in {other.name_en}"})
    return flags
