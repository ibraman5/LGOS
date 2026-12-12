"""Oversight & integrity API. See models for the independence rules this enforces."""

from __future__ import annotations

import hashlib
import secrets
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import audit, ratelimit
from app.core.authz import Principal
from app.core.deps import client_ip, enabled_modules, forbid, require, require_module
from app.core.notify import notify
from app.db import get_db, utcnow
from app.org.models import OrgUnit
from app.oversight.models import AuditFinding, FindingResponse, IntegrityReport, InterestDeclaration

router = APIRouter(prefix="/api/oversight", tags=["oversight"], dependencies=[Depends(require_module("oversight"))])
public = APIRouter(prefix="/api/public", tags=["public"])

REPORT_CATEGORIES = ("bribery", "misuse_of_funds", "conflict_of_interest", "abuse_of_power", "fraud", "other")


def _oversight_units(db: Session) -> list[OrgUnit]:
    return list(db.scalars(select(OrgUnit).where(OrgUnit.independence == "oversight", OrgUnit.status == "active")))


def finding_out(f: AuditFinding, db: Session | None = None) -> dict:
    out = {k: getattr(f, k) for k in ("id", "ref", "oversight_unit_id", "subject_unit_id", "title", "description",
                                       "recommendation", "severity", "status", "due_date", "closed_at", "closure_note",
                                       "created_at")}
    out["overdue"] = bool(f.due_date and f.status not in ("closed",) and f.due_date < date.today())
    if db is not None:
        out["responses"] = [{"at": r.at, "side": r.side, "text": r.text, "action_plan": r.action_plan, "progress": r.progress}
                            for r in db.scalars(select(FindingResponse).where(FindingResponse.finding_id == f.id)
                                                .order_by(FindingResponse.at))]
    return out


def _visible(p: Principal, f: AuditFinding) -> bool:
    return p.can("oversight.manage", unit_id=f.oversight_unit_id) or p.can("oversight.read", unit_id=f.oversight_unit_id) \
        or p.can("oversight.respond", unit_id=f.subject_unit_id)


@router.get("/findings")
def findings(status: str | None = None, db: Session = Depends(get_db),
             p: Principal = Depends(require("oversight.read", "oversight.manage", "oversight.respond"))):
    q = select(AuditFinding).order_by(AuditFinding.severity.desc(), AuditFinding.created_at.desc())
    if status == "open":
        q = q.where(AuditFinding.status != "closed")
    elif status:
        q = q.where(AuditFinding.status == status)
    return [finding_out(f) for f in db.scalars(q) if _visible(p, f)]


@router.get("/findings/{fid}")
def finding(fid: int, db: Session = Depends(get_db), p: Principal = Depends(require("oversight.read", "oversight.manage", "oversight.respond"))):
    f = db.get(AuditFinding, fid)
    if f is None or not _visible(p, f):
        raise HTTPException(404, "Not found")
    out = finding_out(f, db)
    out["can_close"] = p.can("oversight.manage", unit_id=f.oversight_unit_id) and f.status != "closed"
    out["can_respond"] = p.can("oversight.respond", unit_id=f.subject_unit_id) and f.status != "closed"
    return out


class FindingIn(BaseModel):
    oversight_unit_id: int
    subject_unit_id: int
    title: str = Field(..., min_length=5)
    description: str = Field(..., min_length=10)
    recommendation: str = Field(..., min_length=10)
    severity: int = Field(2, ge=1, le=4)
    due_date: date | None = None


@router.post("/findings", status_code=201)
def open_finding(body: FindingIn, db: Session = Depends(get_db), p: Principal = Depends(require("oversight.manage"))):
    ou = db.get(OrgUnit, body.oversight_unit_id)
    if ou is None or ou.independence != "oversight" or not p.can("oversight.manage", unit_id=ou.id):
        raise forbid("Findings are opened by an oversight body you belong to.")
    n = len(db.scalars(select(AuditFinding.id)).all()) + 1
    f = AuditFinding(ref=f"AF-{utcnow():%Y}-{n:03d}", opened_by=p.id, **body.model_dump())
    db.add(f)
    db.flush()
    from app.core.notify import nearest_heads
    notify(db, nearest_heads(db, f.subject_unit_id), f"Audit finding {f.ref}: {f.title}", link=f"/oversight?finding={f.id}")
    audit.record(db, actor=p, action="oversight.finding", entity_type="audit_finding", entity_id=f.id,
                 summary=f"{f.ref} opened (severity {f.severity})", ip=p.ip)
    db.commit()
    return finding_out(f, db)


class ResponseIn(BaseModel):
    text: str = Field(..., min_length=10)
    action_plan: str | None = None
    progress: int | None = Field(None, ge=0, le=100)


@router.post("/findings/{fid}/respond")
def respond(fid: int, body: ResponseIn, db: Session = Depends(get_db),
            p: Principal = Depends(require("oversight.respond", "oversight.manage"))):
    f = db.get(AuditFinding, fid)
    if f is None or not _visible(p, f):
        raise HTTPException(404, "Not found")
    if f.status == "closed":
        raise HTTPException(409, "Finding is closed.")
    if p.can("oversight.manage", unit_id=f.oversight_unit_id):
        side = "oversight"
    elif p.can("oversight.respond", unit_id=f.subject_unit_id):
        side = "executive"
        f.status = "implementing" if (body.progress or 0) > 0 else "responded"
    else:
        raise forbid()
    db.add(FindingResponse(finding_id=f.id, author_id=p.id, side=side, text=body.text, action_plan=body.action_plan,
                           progress=body.progress))
    audit.record(db, actor=p, action="oversight.response", entity_type="audit_finding", entity_id=f.id,
                 summary=f"{f.ref}: {side} response", ip=p.ip)
    db.commit()
    return finding(fid, db, p)


class CloseIn(BaseModel):
    action: str = Field(..., pattern="^(close|escalate|reopen)$")
    note: str = Field(..., min_length=5)


@router.post("/findings/{fid}/decide")
def decide(fid: int, body: CloseIn, db: Session = Depends(get_db), p: Principal = Depends(require("oversight.manage"))):
    f = db.get(AuditFinding, fid)
    if f is None:
        raise HTTPException(404, "Not found")
    if not p.can("oversight.manage", unit_id=f.oversight_unit_id):
        raise forbid("Only the oversight body that opened a finding can close or escalate it.")
    if body.action == "close":
        f.status, f.closed_by, f.closed_at, f.closure_note = "closed", p.id, utcnow(), body.note
    elif body.action == "escalate":
        f.status = "escalated"
    else:
        f.status, f.closed_at = "open", None
    audit.record(db, actor=p, action=f"oversight.{body.action}", entity_type="audit_finding", entity_id=f.id,
                 summary=f"{f.ref}: {body.action}", justification=body.note, ip=p.ip)
    db.commit()
    return finding(fid, db, p)


# ---------------------------------------------------------------- integrity reports (staff side: oversight only)
def report_out(r: IntegrityReport) -> dict:
    return {k: getattr(r, k) for k in ("id", "ref", "category", "subject_unit_id", "description", "channel", "status",
                                       "public_note", "handler_unit_id", "created_at")}


def _report_scope(db: Session, p: Principal) -> list[int]:
    return [u.id for u in _oversight_units(db) if p.can("oversight.manage", unit_id=u.id)]


@router.get("/integrity-reports")
def integrity_reports(db: Session = Depends(get_db), p: Principal = Depends(require("oversight.manage"))):
    scope = _report_scope(db, p)
    if not scope:
        raise forbid("Integrity reports are handled by oversight bodies only.")
    q = select(IntegrityReport).where(or_(IntegrityReport.handler_unit_id.in_(scope), IntegrityReport.handler_unit_id.is_(None)))
    return [report_out(r) for r in db.scalars(q.order_by(IntegrityReport.created_at.desc()))]


class ReportUpdateIn(BaseModel):
    status: str = Field(..., pattern="^(assessing|investigating|referred|closed_substantiated|closed_unsubstantiated)$")
    public_note: str | None = Field(None, max_length=1000)


@router.post("/integrity-reports/{rid}")
def update_report(rid: int, body: ReportUpdateIn, db: Session = Depends(get_db), p: Principal = Depends(require("oversight.manage"))):
    r = db.get(IntegrityReport, rid)
    scope = _report_scope(db, p)
    if r is None or not scope or (r.handler_unit_id and r.handler_unit_id not in scope):
        raise HTTPException(404, "Not found")
    r.status, r.handler_unit_id = body.status, r.handler_unit_id or scope[0]
    if body.public_note is not None:
        r.public_note = body.public_note
    audit.record(db, actor=p, action="integrity.update", entity_type="integrity_report", entity_id=r.id,
                 summary=f"{r.ref} -> {r.status}", sensitive=True, ip=p.ip)
    db.commit()
    return report_out(r)


# ---------------------------------------------------------------- conflict-of-interest declarations
class DeclarationIn(BaseModel):
    vendor_id: int | None = None
    company_id: int | None = None
    nature: str = Field(..., pattern="^(ownership|family|employment|board|other)$")
    details: str | None = None


@router.post("/declarations", status_code=201)
def declare(body: DeclarationIn, db: Session = Depends(get_db), p: Principal = Depends(require("integrity.declare"))):
    if not body.vendor_id and not body.company_id:
        raise HTTPException(422, "Declare an interest in a vendor or a company.")
    d = InterestDeclaration(user_id=p.id, vendor_id=body.vendor_id, company_id=body.company_id, nature=body.nature,
                            details=body.details, declared_on=date.today())
    db.add(d)
    db.flush()
    audit.record(db, actor=p, action="integrity.declare", entity_type="interest_declaration", entity_id=d.id,
                 summary="Conflict-of-interest declaration filed", sensitive=True, ip=p.ip)
    db.commit()
    return {"id": d.id}


@router.get("/declarations")
def declarations(mine: bool = True, db: Session = Depends(get_db),
                 p: Principal = Depends(require("integrity.declare", "oversight.manage"))):
    q = select(InterestDeclaration).order_by(InterestDeclaration.declared_on.desc())
    if mine or not _report_scope(db, p):
        q = q.where(InterestDeclaration.user_id == p.id)
    return [{k: getattr(d, k) for k in ("id", "user_id", "vendor_id", "company_id", "nature", "details", "declared_on", "ended_on")}
            for d in db.scalars(q)]


@router.post("/declarations/{did}/end")
def end_declaration(did: int, db: Session = Depends(get_db), p: Principal = Depends(require("integrity.declare"))):
    d = db.get(InterestDeclaration, did)
    if d is None or d.user_id != p.id:
        raise HTTPException(404, "Not found")
    d.ended_on = date.today()
    audit.record(db, actor=p, action="integrity.declare_end", entity_type="interest_declaration", entity_id=d.id,
                 summary="Declaration ended", sensitive=True, ip=p.ip)
    db.commit()
    return {"ok": True}


def active_interest(db: Session, user_id: int, *, vendor_id: int | None = None, company_id: int | None = None) -> bool:
    q = select(InterestDeclaration.id).where(InterestDeclaration.user_id == user_id, InterestDeclaration.ended_on.is_(None))
    conds = []
    if vendor_id:
        conds.append(InterestDeclaration.vendor_id == vendor_id)
    if company_id:
        conds.append(InterestDeclaration.company_id == company_id)
    if not conds:
        return False
    return db.scalar(q.where(or_(*conds)).limit(1)) is not None


# ---------------------------------------------------------------- public, anonymous channel
class PublicReportIn(BaseModel):
    category: str
    description: str = Field(..., min_length=30, max_length=6000)
    subject_unit_id: int | None = None


@public.post("/integrity", status_code=201)
def submit_report(body: PublicReportIn, request: Request, db: Session = Depends(get_db)):
    """Anonymous: no account, no IP or user agent stored. The tracking code is shown once; only its hash is kept."""
    if "oversight" not in enabled_modules(db):
        raise HTTPException(404, "Not available.")
    ratelimit.hit("integrity:" + hashlib.sha256(client_ip(request).encode()).hexdigest()[:16], 5, 3600)
    if body.category not in REPORT_CATEGORIES:
        raise HTTPException(422, f"category must be one of {REPORT_CATEGORIES}")
    code = secrets.token_urlsafe(12)
    n = len(db.scalars(select(IntegrityReport.id)).all()) + 1
    units = _oversight_units(db)
    r = IntegrityReport(ref=f"IR-{utcnow():%Y}-{n:04d}", tracking_hash=hashlib.sha256(code.encode()).hexdigest(),
                        category=body.category, description=body.description, subject_unit_id=body.subject_unit_id,
                        channel="portal", handler_unit_id=units[0].id if units else None)
    db.add(r)
    db.flush()
    audit.record(db, action="integrity.received", entity_type="integrity_report", entity_id=r.id,
                 summary=f"Integrity report {r.ref} received (anonymous)", sensitive=True)  # deliberately no ip
    db.commit()
    return {"ref": r.ref, "tracking_code": code,
            "note": "Keep this code. It is the only way to follow your report; it cannot be recovered."}


@public.get("/integrity/{code}")
def track_report(code: str, request: Request, db: Session = Depends(get_db)):
    ratelimit.hit("integrity-track:" + hashlib.sha256(client_ip(request).encode()).hexdigest()[:16], 20)
    r = db.scalar(select(IntegrityReport).where(IntegrityReport.tracking_hash == hashlib.sha256(code.encode()).hexdigest()))
    if r is None:
        raise HTTPException(404, "Unknown tracking code.")
    return {"ref": r.ref, "status": r.status, "public_note": r.public_note}
