"""Institutional memory API."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import current_principal, forbid, require, require_module
from app.core.models import Notification, User
from app.db import get_db, utcnow
from app.memory import service
from app.memory.models import (
    DECISION_KINDS,
    Decision,
    DecisionLink,
    DecisionOutcome,
    Directive,
    HandoverBrief,
    Lesson,
)

router = APIRouter(prefix="/api/memory", tags=["memory"], dependencies=[Depends(require_module("memory"))])


class LinkIn(BaseModel):
    entity_type: str = Field(..., pattern="^(org_unit|project|company|district|plan|scenario)$")
    entity_id: int


class DecisionIn(BaseModel):
    title: str = Field(..., min_length=5, max_length=300)
    kind: str = "administrative"
    context: str = Field(..., min_length=10)
    options: list[dict] = []
    decision_text: str = Field(..., min_length=5)
    rationale: str = Field(..., min_length=5)
    expected_outcomes: list[dict] = []
    review_date: date | None = None
    tags: list[str] = []
    links: list[LinkIn] = []


class OutcomeIn(BaseModel):
    metric: str
    expected: str | None = None
    actual: str
    assessment: str = Field(..., pattern="^(achieved|partial|not_achieved|too_early)$")
    notes: str | None = None


class ReviewIn(BaseModel):
    note: str = Field(..., min_length=3)


class DirectiveIn(BaseModel):
    text: str = Field(..., min_length=5)
    unit_id: int
    due_date: date
    decision_id: int | None = None


class DirectiveProgressIn(BaseModel):
    progress: int = Field(..., ge=0, le=100)
    note: str = Field(..., min_length=2)
    status: str | None = Field(None, pattern="^(open|in_progress|done|cancelled)$")


class LessonIn(BaseModel):
    title: str
    body: str
    entity_type: str | None = None
    entity_id: int | None = None
    tags: list[str] = []


def _unit_links(d: Decision) -> list[int]:
    return [x.entity_id for x in d.links if x.entity_type == "org_unit"]


def _can_read_decision(p: Principal, d: Decision) -> bool:
    units = _unit_links(d)
    if not units:
        return p.has_global("memory.read") or d.proposed_by == p.id
    return any(p.can("memory.read", u) for u in units) or d.proposed_by == p.id


def decision_out(db: Session, d: Decision) -> dict:
    return {**service.decision_brief(d), "context": d.context, "options": d.options, "tags": d.tags,
            "proposed_by": d.proposed_by, "proposed_by_name": service._name(db, d.proposed_by),
            "approved_by": d.approved_by, "approved_by_name": service._name(db, d.approved_by),
            "source": d.source, "superseded_by_id": d.superseded_by_id, "created_at": d.created_at,
            "links": [{"entity_type": x.entity_type, "entity_id": x.entity_id} for x in d.links]}


def create_decision(db: Session, body: DecisionIn, proposed_by: int, *, source: str = "manual") -> Decision:
    if body.kind not in DECISION_KINDS:
        raise HTTPException(422, {"kind": f"one of {DECISION_KINDS}"})
    n = (db.scalar(select(func.count()).select_from(Decision)) or 0) + 1
    d = Decision(ref=f"DEC-{date.today().year}-{n:04d}", title=body.title, kind=body.kind, context=body.context,
                 options=body.options, decision_text=body.decision_text, rationale=body.rationale,
                 expected_outcomes=body.expected_outcomes, review_date=body.review_date, tags=body.tags,
                 proposed_by=proposed_by, source=source,
                 links=[DecisionLink(entity_type=x.entity_type, entity_id=x.entity_id) for x in body.links])
    db.add(d)
    db.flush()
    return d


@router.get("/decisions")
def list_decisions(status: str | None = None, kind: str | None = None, unit_id: int | None = None,
                   due_for_review: bool = False, p: Principal = Depends(require("memory.read")),
                   db: Session = Depends(get_db)):
    stmt = select(Decision).order_by(Decision.id.desc())
    if status:
        stmt = stmt.where(Decision.status == status)
    if kind:
        stmt = stmt.where(Decision.kind == kind)
    if unit_id:
        stmt = stmt.join(DecisionLink).where(DecisionLink.entity_type == "org_unit",
                                             DecisionLink.entity_id.in_(service.lineage_units(db, unit_id)))
    rows = [d for d in db.scalars(stmt.limit(500)).unique() if _can_read_decision(p, d)]
    if due_for_review:
        today = date.today()
        rows = [d for d in rows if d.status == "approved" and d.review_date and d.review_date <= today and not d.outcomes]
    return [decision_out(db, d) for d in rows]


@router.post("/decisions", status_code=201)
def new_decision(body: DecisionIn, p: Principal = Depends(require("memory.write")), db: Session = Depends(get_db)):
    for link in body.links:
        if link.entity_type == "org_unit" and not p.can("memory.write", link.entity_id):
            raise forbid("You cannot record decisions for that unit.")
    d = create_decision(db, body, p.id)
    audit.record(db, actor=p, action="decision.draft", entity_type="decision", entity_id=d.id,
                 summary=f"Decision {d.ref} drafted: {d.title}")
    db.commit()
    return decision_out(db, d)


def _decision(db: Session, decision_id: int) -> Decision:
    d = db.get(Decision, decision_id)
    if d is None:
        raise HTTPException(404, "Decision not found")
    return d


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: int, p: Principal = Depends(require("memory.read")), db: Session = Depends(get_db)):
    d = _decision(db, decision_id)
    if not _can_read_decision(p, d):
        raise forbid()
    return decision_out(db, d)


@router.post("/decisions/{decision_id}/propose")
def propose(decision_id: int, p: Principal = Depends(require("memory.write")), db: Session = Depends(get_db)):
    d = _decision(db, decision_id)
    if d.status != "draft" or d.proposed_by != p.id:
        raise HTTPException(409, "Only the author can propose a draft.")
    d.status = "proposed"
    audit.record(db, actor=p, action="decision.propose", entity_type="decision", entity_id=d.id,
                 summary=f"Decision {d.ref} proposed for approval")
    db.commit()
    return decision_out(db, d)


def _decide(db: Session, p: Principal, d: Decision, approve: bool, note: str) -> dict:
    if d.status != "proposed":
        raise HTTPException(409, "Only proposed decisions can be decided.")
    units = _unit_links(d)
    if d.kind == "regulatory":
        if not p.has_any("legislation.enact"):
            raise forbid("Regulatory decisions require council authority.")
        if d.proposed_by == p.id:
            raise forbid("The council account cannot decide a regulatory decision it proposed.")
        if len(note.strip()) < 5:
            raise HTTPException(422, "A council vote reference and outcome are required.")
        permission = "legislation.enact"
    else:
        if not p.has_direct_role("governor") or not p.has_any("decision.approve"):
            raise forbid("Executive decisions are decided by the Governor.")
        if d.proposed_by == p.id and not approve:
            raise forbid("The Governor may approve, but not reject, their own executive proposal.")
        permission = "decision.approve"
    if units and not all(p.can(permission, u) for u in units):
        raise forbid("Your approval authority does not cover every unit this decision affects.")
    if not units and not p.has_global(permission):
        raise forbid("Government-wide decisions need government-wide approval authority.")
    d.status = "approved" if approve else "rejected"
    d.approved_by, d.decided_at = p.id, utcnow()
    audit.record(db, actor=p, action="decision.approve" if approve else "decision.reject", entity_type="decision",
                 entity_id=d.id, summary=f"Decision {d.ref} {'approved' if approve else 'rejected'}",
                 justification=note, approved_by=p.id if approve else None)
    db.add(Notification(user_id=d.proposed_by, title=f"{d.ref}: {'اعتُمد' if approve else 'رُفض'} / {d.status}",
                        body=note, link=f"/memory/decisions/{d.id}"))
    db.commit()
    return decision_out(db, d)


@router.post("/decisions/{decision_id}/approve")
def approve(decision_id: int, body: ReviewIn, p: Principal = Depends(require("decision.approve", "legislation.enact")),
            db: Session = Depends(get_db)):
    return _decide(db, p, _decision(db, decision_id), True, body.note)


@router.post("/decisions/{decision_id}/reject")
def reject(decision_id: int, body: ReviewIn, p: Principal = Depends(require("decision.approve", "legislation.enact")),
           db: Session = Depends(get_db)):
    return _decide(db, p, _decision(db, decision_id), False, body.note)


@router.post("/decisions/{decision_id}/outcomes", status_code=201)
def add_outcome(decision_id: int, body: OutcomeIn, p: Principal = Depends(require("memory.write")),
                db: Session = Depends(get_db)):
    d = _decision(db, decision_id)
    if d.status != "approved":
        raise HTTPException(409, "Outcomes are recorded for approved decisions.")
    if not _can_read_decision(p, d):
        raise forbid()
    o = DecisionOutcome(decision_id=d.id, metric=body.metric, expected=body.expected, actual=body.actual,
                        assessment=body.assessment, notes=body.notes, recorded_by=p.id)
    db.add(o)
    audit.record(db, actor=p, action="decision.outcome", entity_type="decision", entity_id=d.id,
                 summary=f"Outcome recorded for {d.ref}: {body.metric} = {body.actual} ({body.assessment})")
    db.commit()
    db.refresh(d)
    return decision_out(db, d)


@router.post("/decisions/{decision_id}/supersede/{new_id}")
def supersede(decision_id: int, new_id: int, p: Principal = Depends(require("decision.approve")),
              db: Session = Depends(get_db)):
    old, new = _decision(db, decision_id), _decision(db, new_id)
    if new.status != "approved" or old.status != "approved":
        raise HTTPException(409, "Both decisions must be approved.")
    old.status, old.superseded_by_id = "superseded", new.id
    audit.record(db, actor=p, action="decision.supersede", entity_type="decision", entity_id=old.id,
                 summary=f"{old.ref} superseded by {new.ref}")
    db.commit()
    return decision_out(db, old)


# ---------------------------------------------------------------- directives
def directive_out(db: Session, x: Directive) -> dict:
    return {"id": x.id, "ref": x.ref, "text": x.text, "issued_by": x.issued_by,
            "issued_by_name": service._name(db, x.issued_by), "issued_at": x.issued_at, "unit_id": x.unit_id,
            "due_date": x.due_date, "status": x.status, "progress": x.progress, "progress_notes": x.progress_notes,
            "overdue": x.is_overdue, "completed_at": x.completed_at, "decision_id": x.decision_id}


@router.get("/directives")
def list_directives(status: str | None = None, overdue_only: bool = False,
                    p: Principal = Depends(require("memory.read", "directive.update")), db: Session = Depends(get_db)):
    scope = p.unit_scope("memory.read") | p.unit_scope("directive.update")
    stmt = select(Directive).where(Directive.unit_id.in_(scope)).order_by(Directive.due_date)
    if status:
        stmt = stmt.where(Directive.status == status)
    rows = [directive_out(db, x) for x in db.scalars(stmt)]
    return [r for r in rows if r["overdue"]] if overdue_only else rows


@router.post("/directives", status_code=201)
def issue_directive(body: DirectiveIn, p: Principal = Depends(require("directive.issue")), db: Session = Depends(get_db)):
    if not p.can("directive.issue", body.unit_id):
        raise forbid()
    n = (db.scalar(select(func.count()).select_from(Directive)) or 0) + 1
    x = Directive(ref=f"DIR-{date.today().year}-{n:04d}", text=body.text, issued_by=p.id, unit_id=body.unit_id,
                  due_date=body.due_date, decision_id=body.decision_id)
    db.add(x)
    db.flush()
    from app.core.models import RoleAssignment
    heads: list[int] = []
    for uid in [body.unit_id, *p.org.ancestors(body.unit_id)]:  # nearest unit that has a head is responsible
        heads = db.scalars(select(RoleAssignment.user_id).where(RoleAssignment.scope_unit_id == uid,
                                                                RoleAssignment.is_unit_head.is_(True),
                                                                RoleAssignment.revoked_at.is_(None))).all()
        if heads:
            break
    for uid in heads:
        db.add(Notification(user_id=uid, title=f"توجيه جديد {x.ref} / New directive {x.ref}", body=body.text[:300],
                            link="/memory/directives"))
    audit.record(db, actor=p, action="directive.issue", entity_type="directive", entity_id=x.id,
                 summary=f"Directive {x.ref} issued to unit {body.unit_id}, due {body.due_date}")
    db.commit()
    return directive_out(db, x)


@router.post("/directives/{directive_id}/progress")
def directive_progress(directive_id: int, body: DirectiveProgressIn, p: Principal = Depends(require("directive.update")),
                       db: Session = Depends(get_db)):
    x = db.get(Directive, directive_id)
    if x is None:
        raise HTTPException(404, "Directive not found")
    if not p.can("directive.update", x.unit_id):
        raise forbid()
    x.progress = body.progress
    x.progress_notes = [*x.progress_notes, {"at": utcnow().isoformat(), "by": p.full_name, "note": body.note,
                                            "progress": body.progress}]
    x.status = body.status or ("done" if body.progress == 100 else "in_progress")
    if x.status == "done":
        x.completed_at = utcnow()
    audit.record(db, actor=p, action="directive.progress", entity_type="directive", entity_id=x.id,
                 summary=f"{x.ref}: {body.progress}% – {body.note[:120]}")
    db.commit()
    return directive_out(db, x)


# ---------------------------------------------------------------- lessons, timeline, search, handover
@router.post("/lessons", status_code=201)
def add_lesson(body: LessonIn, p: Principal = Depends(require("memory.write")), db: Session = Depends(get_db)):
    le = Lesson(title=body.title, body=body.body, entity_type=body.entity_type, entity_id=body.entity_id,
                tags=body.tags, author_id=p.id)
    db.add(le)
    db.flush()
    audit.record(db, actor=p, action="memory.lesson", entity_type="lesson", entity_id=le.id,
                 summary=f"Lesson recorded: {le.title}")
    db.commit()
    return {"id": le.id, "title": le.title}


@router.get("/lessons")
def list_lessons(p: Principal = Depends(require("memory.read")), db: Session = Depends(get_db)):
    return [{"id": le.id, "title": le.title, "body": le.body, "entity_type": le.entity_type,
             "entity_id": le.entity_id, "tags": le.tags, "created_at": le.created_at}
            for le in db.scalars(select(Lesson).order_by(Lesson.created_at.desc()).limit(200))]


@router.get("/timeline/{entity_type}/{entity_id}")
def get_timeline(entity_type: str, entity_id: int, p: Principal = Depends(require("memory.read")),
                 db: Session = Depends(get_db)):
    if entity_type == "org_unit" and not p.can("memory.read", entity_id):
        raise forbid()
    return service.timeline(db, entity_type, entity_id)


@router.get("/search")
def search(q: str = Query(..., min_length=2), p: Principal = Depends(require("memory.read")),
           db: Session = Depends(get_db)):
    results = service.search(db, q)
    out = []
    for r in results:
        if r["type"] == "decision" and not _can_read_decision(p, db.get(Decision, r["id"])):
            continue
        out.append(r)
    return out


@router.post("/handover/{unit_id}", status_code=201)
def make_handover(unit_id: int, incoming_user_id: int | None = None, p: Principal = Depends(current_principal),
                  db: Session = Depends(get_db)):
    if not (p.can("memory.read", unit_id) and (p.can("memory.write", unit_id) or p.can("admin.roles", unit_id))):
        raise forbid()
    if incoming_user_id and not db.get(User, incoming_user_id):
        raise HTTPException(404, "User not found")
    brief = service.generate_handover(db, unit_id, outgoing_user_id=None, incoming_user_id=incoming_user_id, actor=p)
    db.commit()
    return {"id": brief.id, "content": brief.content, "generated_at": brief.generated_at}


@router.get("/handover")
def list_handovers(unit_id: int | None = None, p: Principal = Depends(require("memory.read")),
                   db: Session = Depends(get_db)):
    stmt = select(HandoverBrief).order_by(HandoverBrief.generated_at.desc())
    if unit_id:
        stmt = stmt.where(HandoverBrief.unit_id == unit_id)
    return [{"id": b.id, "unit_id": b.unit_id, "trigger": b.trigger, "generated_at": b.generated_at,
             "outgoing": service._name(db, b.outgoing_user_id), "incoming": service._name(db, b.incoming_user_id),
             "unit_name_ar": b.content["unit"]["name_ar"], "unit_name_en": b.content["unit"]["name_en"]}
            for b in db.scalars(stmt.limit(100)) if p.can("memory.read", b.unit_id)]


@router.get("/handover/brief/{brief_id}")
def get_handover(brief_id: int, p: Principal = Depends(require("memory.read")), db: Session = Depends(get_db)):
    b = db.get(HandoverBrief, brief_id)
    if b is None:
        raise HTTPException(404, "Brief not found")
    if not p.can("memory.read", b.unit_id):
        raise forbid()
    return {"id": b.id, "unit_id": b.unit_id, "trigger": b.trigger, "generated_at": b.generated_at,
            "content": b.content}
