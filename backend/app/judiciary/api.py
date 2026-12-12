"""Courts & local legislation API.

* Case details: only principals whose grant covers the court unit (judicial domain, or anchored inside the
  court's subtree). Executive grants - even government-wide - never qualify (see core/authz).
* Executives may hold `judiciary.stats`: aggregate counts and durations, no titles, parties or texts.
* Judgments: issued once by a judge, immutable (DB trigger); corrections are separate records.
* Regulations: public law. Drafted by the executive, enacted by the council - never by the drafter.
"""

from __future__ import annotations

import hashlib
import statistics
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, utcnow
from app.judiciary.models import CASE_KINDS, CourtCase, Hearing, Judgment, JudgmentCorrection, Regulation
from app.judiciary.service import new_ref
from app.ops.models import Violation
from app.org.models import OrgUnit

router = APIRouter(prefix="/api/judiciary", tags=["judiciary"], dependencies=[Depends(require_module("judiciary"))])
public = APIRouter(prefix="/api/public", tags=["public"])


def _case(db: Session, p: Principal, case_id: int, perm: str = "judiciary.read") -> CourtCase:
    c = db.get(CourtCase, case_id)
    if c is None:
        raise HTTPException(404, "Not found")
    if not p.can(perm, unit_id=c.court_unit_id):
        raise forbid("Court records are accessible only to the judiciary.")
    return c


def case_out(c: CourtCase, db: Session, full: bool = False) -> dict:
    out = {"id": c.id, "ref": c.ref, "kind": c.kind, "title": c.title, "status": c.status, "filed_at": c.filed_at,
           "court_unit_id": c.court_unit_id, "judge_user_id": c.judge_user_id, "violation_id": c.violation_id,
           "respondent_unit_id": c.respondent_unit_id, "closed_at": c.closed_at, "parties": c.parties}
    if full:
        out["hearings"] = [{"id": h.id, "at": h.at, "room": h.room, "outcome": h.outcome}
                           for h in db.scalars(select(Hearing).where(Hearing.case_id == c.id).order_by(Hearing.at))]
        j = db.scalar(select(Judgment).where(Judgment.case_id == c.id))
        out["judgment"] = None if j is None else {
            "id": j.id, "issued_at": j.issued_at, "outcome": j.outcome, "summary": j.summary, "text": j.text, "sha256": j.sha256,
            "corrections": [{"issued_at": x.issued_at, "text": x.text} for x in db.scalars(
                select(JudgmentCorrection).where(JudgmentCorrection.judgment_id == j.id).order_by(JudgmentCorrection.issued_at))]}
    return out


@router.get("/stats")
def stats(db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.stats", "judiciary.read"))):
    """Aggregate only - safe for the executive. No titles, parties, texts or judge identities."""
    rows = db.execute(select(CourtCase.kind, CourtCase.status, CourtCase.filed_at, CourtCase.closed_at,
                             CourtCase.respondent_unit_id)).all()
    outcomes = db.execute(select(CourtCase.kind, Judgment.outcome, Judgment.issued_at, CourtCase.filed_at)
                          .join(Judgment, Judgment.case_id == CourtCase.id)).all()
    by_kind: dict[str, dict] = {}
    for kind, st, *_ in rows:
        k = by_kind.setdefault(kind, {"kind": kind, "total": 0, "pending": 0, "decided": 0})
        k["total"] += 1
        k["pending" if st in ("filed", "scheduled", "in_session") else "decided"] += 1
    durations = [(i - f).days for _, _, i, f in outcomes]
    against: dict[int, int] = {}
    for *_, ru in rows:
        if ru:
            against[ru] = against.get(ru, 0) + 1
    appeal_outcomes: dict[str, int] = {}
    for kind, outcome, *_ in outcomes:
        if kind == "municipal_violation_appeal":
            appeal_outcomes[outcome] = appeal_outcomes.get(outcome, 0) + 1
    return {"by_kind": list(by_kind.values()), "pending": sum(k["pending"] for k in by_kind.values()),
            "median_days_to_judgment": statistics.median(durations) if durations else None,
            "violation_appeals": appeal_outcomes,
            "cases_against_units": [{"unit_id": u, "cases": n} for u, n in sorted(against.items(), key=lambda x: -x[1])],
            "note": "Aggregate statistics only. Case details are available to the judiciary alone."}


@router.get("/cases")
def list_cases(status: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.read"))):
    courts = [u.id for u in db.scalars(select(OrgUnit).where(OrgUnit.independence == "judicial"))]
    allowed = [cid for cid in courts if p.can("judiciary.read", unit_id=cid)]
    q = select(CourtCase).where(CourtCase.court_unit_id.in_(allowed)).order_by(CourtCase.filed_at.desc())
    if status == "pending":
        q = q.where(CourtCase.status.in_(("filed", "scheduled", "in_session")))
    elif status:
        q = q.where(CourtCase.status == status)
    return [case_out(c, db) for c in db.scalars(q)]


@router.get("/cases/{case_id}")
def get_case(case_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.read"))):
    c = _case(db, p, case_id)
    out = case_out(c, db, full=True)
    if c.violation_id:
        v = db.get(Violation, c.violation_id)
        out["violation"] = {"ref": v.ref, "kind": v.kind, "fine_amount": str(v.fine_amount or 0), "description": v.description,
                            "appeal_status": v.appeal_status}
    return out


class CaseIn(BaseModel):
    court_unit_id: int
    kind: str
    title: str = Field(..., min_length=5)
    parties: list[dict] = []
    respondent_unit_id: int | None = None


@router.post("/cases", status_code=201)
def file_case(body: CaseIn, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.manage"))):
    court = db.get(OrgUnit, body.court_unit_id)
    if court is None or court.independence != "judicial":
        raise HTTPException(422, "Cases are filed with a court unit.")
    if not p.can("judiciary.manage", unit_id=court.id):
        raise forbid()
    if body.kind not in CASE_KINDS:
        raise HTTPException(422, f"kind must be one of {CASE_KINDS}")
    c = CourtCase(ref=new_ref(), court_unit_id=court.id, kind=body.kind, title=body.title, parties=body.parties,
                  respondent_unit_id=body.respondent_unit_id)
    db.add(c)
    db.flush()
    audit.record(db, actor=p, action="court.file", entity_type="court_case", entity_id=c.id, summary=f"Case {c.ref} filed", ip=p.ip)
    db.commit()
    return case_out(c, db)


class AssignIn(BaseModel):
    judge_user_id: int


@router.post("/cases/{case_id}/assign")
def assign(case_id: int, body: AssignIn, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.manage"))):
    from app.core.authz import build_principal
    from app.core.models import User
    c = _case(db, p, case_id, "judiciary.manage")
    judge = db.get(User, body.judge_user_id)
    if judge is None or not build_principal(db, judge, mfa_passed=True).can("judiciary.judge", unit_id=c.court_unit_id):
        raise HTTPException(422, "That user is not a judge of this court.")
    c.judge_user_id = judge.id
    audit.record(db, actor=p, action="court.assign", entity_type="court_case", entity_id=c.id,
                 summary=f"{c.ref} assigned to a judge", ip=p.ip)
    db.commit()
    return case_out(c, db)


class HearingIn(BaseModel):
    at: datetime
    room: str | None = None


@router.post("/cases/{case_id}/hearings", status_code=201)
def schedule(case_id: int, body: HearingIn, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.manage"))):
    c = _case(db, p, case_id, "judiciary.manage")
    if c.status in ("judgment", "closed", "withdrawn"):
        raise HTTPException(409, "Case is decided.")
    db.add(Hearing(case_id=c.id, at=body.at, room=body.room))
    c.status = "scheduled"
    audit.record(db, actor=p, action="court.hearing", entity_type="court_case", entity_id=c.id,
                 summary=f"{c.ref}: hearing scheduled", ip=p.ip)
    db.commit()
    return get_case(case_id, db, p)


class JudgmentIn(BaseModel):
    outcome: str = Field(..., pattern="^(upheld|cancelled|modified|for_claimant|for_respondent|dismissed)$")
    summary: str = Field(..., min_length=10)
    text: str = Field(..., min_length=20)
    modified_fine: Decimal | None = Field(None, ge=0)


@router.post("/cases/{case_id}/judgment", status_code=201)
def issue_judgment(case_id: int, body: JudgmentIn, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.judge"))):
    c = _case(db, p, case_id, "judiciary.judge")
    if c.judge_user_id not in (None, p.id):
        raise forbid("Only the judge assigned to this case can issue its judgment.")
    if db.scalar(select(Judgment.id).where(Judgment.case_id == c.id)):
        raise HTTPException(409, "A judgment was already issued. Issue a correction instead.")
    digest = hashlib.sha256(f"{c.ref}\n{body.outcome}\n{body.summary}\n{body.text}".encode()).hexdigest()
    db.add(Judgment(case_id=c.id, judge_user_id=p.id, outcome=body.outcome, summary=body.summary, text=body.text, sha256=digest))
    c.status, c.closed_at, c.judge_user_id = "judgment", utcnow(), p.id
    if c.violation_id:
        v = db.get(Violation, c.violation_id)
        if body.outcome == "cancelled":
            v.appeal_status, v.status = "cancelled", "dismissed"
        elif body.outcome == "modified":
            if body.modified_fine is None:
                raise HTTPException(422, "modified_fine is required when the outcome is 'modified'.")
            v.appeal_status, v.fine_amount = "modified", body.modified_fine
        else:
            v.appeal_status = "upheld"
    audit.record(db, actor=p, action="court.judgment", entity_type="court_case", entity_id=c.id,
                 summary=f"Judgment in {c.ref}: {body.outcome}", data={"sha256": digest}, ip=p.ip)
    db.commit()
    return get_case(case_id, db, p)


class CorrectionIn(BaseModel):
    text: str = Field(..., min_length=10)


@router.post("/cases/{case_id}/judgment/corrections", status_code=201)
def correct(case_id: int, body: CorrectionIn, db: Session = Depends(get_db), p: Principal = Depends(require("judiciary.judge"))):
    c = _case(db, p, case_id, "judiciary.judge")
    j = db.scalar(select(Judgment).where(Judgment.case_id == c.id))
    if j is None:
        raise HTTPException(404, "No judgment to correct.")
    db.add(JudgmentCorrection(judgment_id=j.id, judge_user_id=p.id, text=body.text))
    audit.record(db, actor=p, action="court.correction", entity_type="court_case", entity_id=c.id,
                 summary=f"Correction to judgment in {c.ref}", ip=p.ip)
    db.commit()
    return get_case(case_id, db, p)


# ---------------------------------------------------------------- legislation
def reg_out(r: Regulation) -> dict:
    return {k: getattr(r, k) for k in ("id", "ref", "title_ar", "title_en", "body", "status", "enacted_on", "repealed_on",
                                       "supersedes_id", "tags", "drafted_by", "enacted_by", "created_at")}


@router.get("/regulations")
def regulations(db: Session = Depends(get_db), p: Principal = Depends(require("legislation.draft", "legislation.enact",
                                                                                 "judiciary.read", "judiciary.stats"))):
    return [reg_out(r) for r in db.scalars(select(Regulation).order_by(Regulation.status, Regulation.ref))]


class RegulationIn(BaseModel):
    title_ar: str = Field(..., min_length=5)
    title_en: str = Field(..., min_length=5)
    body: str = Field(..., min_length=20)
    tags: list[str] = []
    supersedes_id: int | None = None


@router.post("/regulations", status_code=201)
def draft(body: RegulationIn, db: Session = Depends(get_db), p: Principal = Depends(require("legislation.draft"))):
    n = len(db.scalars(select(Regulation.id)).all()) + 1
    r = Regulation(ref=f"REG-{utcnow():%Y}-{n:03d}", title_ar=body.title_ar, title_en=body.title_en, body=body.body,
                   tags=body.tags, supersedes_id=body.supersedes_id, drafted_by=p.id)
    db.add(r)
    db.flush()
    audit.record(db, actor=p, action="regulation.draft", entity_type="regulation", entity_id=r.id, summary=f"{r.ref} drafted", ip=p.ip)
    db.commit()
    return reg_out(r)


class StageIn(BaseModel):
    action: str = Field(..., pattern="^(submit|enact|reject|repeal)$")
    note: str | None = None


@router.post("/regulations/{reg_id}/stage")
def stage(reg_id: int, body: StageIn, db: Session = Depends(get_db),
          p: Principal = Depends(require("legislation.draft", "legislation.enact"))):
    r = db.get(Regulation, reg_id)
    if r is None:
        raise HTTPException(404, "Not found")
    if body.action == "submit":
        if not p.has_any("legislation.draft") or r.status != "draft":
            raise HTTPException(409, "Only drafts can be submitted to the council.")
        r.status = "council_review"
    else:
        if not p.has_any("legislation.enact"):
            raise forbid("Enacting or repealing regulations is the council's power.")
        if body.action in ("enact", "reject", "repeal") and (not body.note or len(body.note.strip()) < 5):
            raise HTTPException(422, "A council vote reference and outcome are required.")
        if body.action in ("enact", "reject") and r.status != "council_review":
            raise HTTPException(409, "The council decides on regulations under review.")
        if body.action == "enact" and r.drafted_by == p.id:
            raise forbid("Separation of powers: the drafter cannot enact their own regulation.")
        if body.action == "enact":
            r.status, r.enacted_by, r.enacted_on = "enacted", p.id, date.today()
            if r.supersedes_id:
                old = db.get(Regulation, r.supersedes_id)
                if old and old.status == "enacted":
                    old.status, old.repealed_on = "repealed", date.today()
        elif body.action == "reject":
            r.status = "draft"
        else:
            if r.status != "enacted":
                raise HTTPException(409, "Only enacted regulations can be repealed.")
            r.status, r.repealed_on = "repealed", date.today()
    audit.record(db, actor=p, action=f"regulation.{body.action}", entity_type="regulation", entity_id=r.id,
                 summary=f"{r.ref}: {body.action}", justification=body.note, ip=p.ip)
    db.commit()
    return reg_out(r)


@public.get("/regulations")
def public_regulations(db: Session = Depends(get_db)):
    """Enacted local law is public."""
    return [{k: v for k, v in reg_out(r).items() if k not in ("drafted_by", "enacted_by")}
            for r in db.scalars(select(Regulation).where(Regulation.status == "enacted").order_by(Regulation.ref))]
