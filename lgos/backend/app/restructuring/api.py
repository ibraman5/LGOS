"""Restructuring plans API: draft → preview → submit → approve (different person) → execute."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import require, require_module
from app.core.models import Notification
from app.db import get_db, jsonable, session_factory, utcnow
from app.restructuring import engine
from app.restructuring.models import RestructuringOperation, RestructuringPlan

router = APIRouter(prefix="/api/restructuring", tags=["restructuring"], dependencies=[Depends(require_module("restructuring"))])


class OperationIn(BaseModel):
    op_type: str
    params: dict[str, Any] = Field(default_factory=dict)
    note: str | None = None


class PlanIn(BaseModel):
    title: str = Field(..., min_length=5, max_length=300)
    justification: str = Field(..., min_length=10)
    effective_year: int | None = None
    operations: list[OperationIn] = Field(default_factory=list)


class ReviewIn(BaseModel):
    note: str = Field(..., min_length=3)


UNIT_KEYS = ("unit_id", "target_id", "admin_parent_id", "financial_parent_id", "oversight_parent_id",
             "supervising_unit_id", "reassign_staff_to", "successor_id")


def affected_units(plan: RestructuringPlan) -> set[int]:
    ids: set[int] = set()
    for op in plan.operations:
        for k in UNIT_KEYS:
            v = op.params.get(k)
            if isinstance(v, int):
                ids.add(v)
        ids.update(v for v in op.params.get("source_ids", []) if isinstance(v, int))
    return ids


def _check_scope(p: Principal, perm: str, plan: RestructuringPlan) -> None:
    outside = [u for u in affected_units(plan) if not p.can(perm, u)]
    if outside:
        raise HTTPException(403, {"message": f"'{perm}' does not cover every unit this plan changes.",
                                  "units_outside_scope": outside})


def _out(plan: RestructuringPlan, full: bool = True) -> dict:
    d = {"id": plan.id, "ref": plan.ref, "title": plan.title, "justification": plan.justification,
         "status": plan.status, "effective_year": plan.effective_year, "created_by": plan.created_by,
         "created_at": plan.created_at, "submitted_at": plan.submitted_at, "approved_by": plan.approved_by,
         "approved_at": plan.approved_at, "approval_note": plan.approval_note, "executed_by": plan.executed_by,
         "executed_at": plan.executed_at, "source": plan.source, "source_ref": plan.source_ref,
         "operations": [{"seq": o.seq, "op_type": o.op_type, "params": o.params, "note": o.note}
                        for o in plan.operations]}
    if full:
        d["preview"], d["result"] = plan.preview, plan.result
    return d


def _get(db: Session, plan_id: int) -> RestructuringPlan:
    plan = db.get(RestructuringPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found")
    return plan


def _set_ops(plan: RestructuringPlan, ops: list[OperationIn]) -> None:
    for o in ops:
        if o.op_type not in engine.OP_TYPES:
            raise HTTPException(422, {"unknown_op_type": o.op_type, "allowed": engine.OP_TYPES})
    plan.operations = [RestructuringOperation(seq=i + 1, op_type=o.op_type, params=o.params, note=o.note)
                       for i, o in enumerate(ops)]


def new_plan(db: Session, actor_id: int, body: PlanIn, *, source: str = "manual",
             source_ref: str | None = None) -> RestructuringPlan:
    year = body.effective_year or date.today().year
    n = (db.scalar(select(func.count()).select_from(RestructuringPlan)) or 0) + 1
    plan = RestructuringPlan(ref=f"RP-{year}-{n:04d}", title=body.title, justification=body.justification,
                             effective_year=year, created_by=actor_id, source=source, source_ref=source_ref)
    _set_ops(plan, body.operations)
    db.add(plan)
    db.flush()
    return plan


@router.get("/plans")
def list_plans(status: str | None = None, p: Principal = Depends(require("org.restructure.draft", "org.restructure.approve",
                                                                           "org.restructure.execute", "org.read")),
               db: Session = Depends(get_db)):
    stmt = select(RestructuringPlan).order_by(RestructuringPlan.id.desc())
    if status:
        stmt = stmt.where(RestructuringPlan.status == status)
    return [_out(x, full=False) for x in db.scalars(stmt.limit(200))]


@router.get("/operation-types")
def op_types(p: Principal = Depends(require("org.restructure.draft", "org.read"))):
    return engine.OP_TYPES


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, p: Principal = Depends(require("org.restructure.draft")), db: Session = Depends(get_db)):
    plan = new_plan(db, p.id, body)
    _check_scope(p, "org.restructure.draft", plan)
    audit.record(db, actor=p, action="restructuring.draft", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} drafted: {plan.title}", justification=plan.justification)
    db.commit()
    return _out(plan)


@router.get("/plans/{plan_id}")
def get_plan(plan_id: int, p: Principal = Depends(require("org.restructure.draft", "org.restructure.approve",
                                                           "org.restructure.execute", "org.read")),
             db: Session = Depends(get_db)):
    return _out(_get(db, plan_id))


@router.put("/plans/{plan_id}")
def update_plan(plan_id: int, body: PlanIn, p: Principal = Depends(require("org.restructure.draft")),
                db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status != "draft":
        raise HTTPException(409, "Only drafts can be edited. A submitted plan must be returned to draft first.")
    if plan.created_by != p.id:
        raise HTTPException(403, "Only the author can edit a draft.")
    plan.title, plan.justification = body.title, body.justification
    plan.effective_year = body.effective_year or plan.effective_year
    _set_ops(plan, body.operations)
    plan.preview = None
    db.flush()
    _check_scope(p, "org.restructure.draft", plan)
    db.commit()
    return _out(plan)


@router.post("/plans/{plan_id}/preview")
def preview_plan(plan_id: int, p: Principal = Depends(require("org.restructure.draft", "org.restructure.approve")),
                 db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status in ("executed",):
        raise HTTPException(409, "Plan already executed; see its result.")
    report = engine.preview(db, plan, p.id)
    plan = _get(db, plan_id)
    plan.preview = jsonable(report)
    db.commit()
    return report


@router.post("/plans/{plan_id}/submit")
def submit_plan(plan_id: int, p: Principal = Depends(require("org.restructure.draft")), db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status != "draft" or plan.created_by != p.id:
        raise HTTPException(409, "Only the author can submit a draft.")
    report = engine.preview(db, plan, p.id)
    plan = _get(db, plan_id)
    plan.preview = jsonable(report)
    if not report["ok"]:
        db.commit()
        raise HTTPException(422, {"message": "The plan cannot be applied as written.", "problems": report["problems"]})
    plan.status, plan.submitted_at = "submitted", utcnow()
    audit.record(db, actor=p, action="restructuring.submit", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} submitted for approval", data={"summary": report["summary"]})
    db.commit()
    return _out(plan)


@router.post("/plans/{plan_id}/return")
def return_to_draft(plan_id: int, body: ReviewIn, p: Principal = Depends(require("org.restructure.approve", "org.restructure.draft")),
                    db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status not in ("submitted", "rejected"):
        raise HTTPException(409, "Only submitted or rejected plans can return to draft.")
    plan.status, plan.approval_note = "draft", body.note
    audit.record(db, actor=p, action="restructuring.return", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} returned to draft", justification=body.note)
    db.commit()
    return _out(plan)


@router.post("/plans/{plan_id}/approve")
def approve_plan(plan_id: int, body: ReviewIn, p: Principal = Depends(require("org.restructure.approve")),
                 db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status != "submitted":
        raise HTTPException(409, "Only submitted plans can be approved.")
    if not p.has_direct_role("governor"):
        raise HTTPException(403, "Only the Governor may approve restructuring plans.")
    _check_scope(p, "org.restructure.approve", plan)
    report = engine.preview(db, plan, p.id)  # re-check against today's data
    plan = _get(db, plan_id)
    plan.preview = jsonable(report)
    if not report["ok"]:
        db.commit()
        raise HTTPException(422, {"message": "Data changed since submission; the plan no longer applies.",
                                  "problems": report["problems"]})
    plan.status, plan.approved_by, plan.approved_at, plan.approval_note = "approved", p.id, utcnow(), body.note
    audit.record(db, actor=p, action="restructuring.approve", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} approved", justification=body.note, approved_by=p.id)
    db.add(Notification(user_id=plan.created_by, title=f"اعتُمدت الخطة {plan.ref} / Plan {plan.ref} approved",
                        body=body.note, link=f"/restructuring/{plan.id}"))
    db.commit()
    return _out(plan)


@router.post("/plans/{plan_id}/reject")
def reject_plan(plan_id: int, body: ReviewIn, p: Principal = Depends(require("org.restructure.approve")),
                db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status != "submitted":
        raise HTTPException(409, "Only submitted plans can be rejected.")
    if not p.has_direct_role("governor"):
        raise HTTPException(403, "Only the Governor may reject restructuring plans.")
    if plan.created_by == p.id:
        raise HTTPException(403, "Separation of duties: the author cannot decide on their own plan.")
    plan.status, plan.approval_note = "rejected", body.note
    audit.record(db, actor=p, action="restructuring.reject", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} rejected", justification=body.note)
    db.add(Notification(user_id=plan.created_by, title=f"رُفضت الخطة {plan.ref} / Plan {plan.ref} rejected",
                        body=body.note, link=f"/restructuring/{plan.id}"))
    db.commit()
    return _out(plan)


@router.post("/plans/{plan_id}/execute")
def execute_plan(plan_id: int, p: Principal = Depends(require("org.restructure.execute")), db: Session = Depends(get_db)):
    plan = _get(db, plan_id)
    if plan.status != "approved":
        raise HTTPException(409, "Only approved plans can be executed.")
    _check_scope(p, "org.restructure.execute", plan)
    db.execute(text("SELECT pg_advisory_xact_lock(7220002)"))  # one structural change at a time
    try:
        report = engine.execute(db, plan, p.id)
    except engine.PlanError as e:
        db.rollback()
        with session_factory()() as s2:  # record the failure independently of the rolled-back work
            failed = s2.get(RestructuringPlan, plan_id)
            failed.status, failed.result = "failed", {"ok": False, "problems": e.problems}
            audit.record(s2, actor=p, action="restructuring.failed", entity_type="restructuring_plan",
                         entity_id=plan_id, summary=f"Plan {failed.ref} failed integrity checks; nothing was changed",
                         data={"problems": e.problems})
            s2.commit()
        raise HTTPException(422, {"message": "Execution stopped; nothing was changed.", "problems": e.problems}) from None
    report["ok"] = True
    plan.status, plan.executed_by, plan.executed_at, plan.result = "executed", p.id, utcnow(), jsonable(report)
    audit.record(db, actor=p, action="restructuring.execute", entity_type="restructuring_plan", entity_id=plan.id,
                 summary=f"Plan {plan.ref} executed: {report['summary']}", data=report["summary"],
                 justification=plan.justification, approved_by=plan.approved_by, sensitive=True)
    db.add(Notification(user_id=plan.created_by, title=f"نُفذت الخطة {plan.ref} / Plan {plan.ref} executed",
                        link=f"/restructuring/{plan.id}"))
    db.commit()
    return _out(plan)
