"""Cases & workflow API (staff side). The citizen side lives in app/portal/api.py."""

from __future__ import annotations

import secrets
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit, files
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, jsonable, utcnow
from app.portal.models import Payment
from app.workflow import engine
from app.workflow.models import CATEGORIES, OPEN_CASE, Case, CaseAttachment, CaseEvent, WorkflowDefinition

router = APIRouter(prefix="/api/workflow", tags=["workflow"], dependencies=[Depends(require_module("workflow"))])


def _err(e: engine.WorkflowError) -> HTTPException:
    return HTTPException(e.status, e.problems if len(e.problems) > 1 else e.problems[0])


class DefinitionIn(BaseModel):
    key: str = Field(..., pattern=r"^[a-z0-9_]{3,60}$")
    name_ar: str = Field(..., min_length=3)
    name_en: str = Field(..., min_length=3)
    category: str = "permit"
    description: str | None = None
    owning_unit_id: int
    form_schema: list[dict] = []
    stages: list[dict] = []
    fee_rules: list[dict] = []
    required_attachments: list[dict] = []
    public: bool = True


def definition_out(d: WorkflowDefinition, db: Session | None = None) -> dict:
    out = {k: getattr(d, k) for k in ("id", "key", "version", "name_ar", "name_en", "category", "description",
                                       "owning_unit_id", "form_schema", "stages", "fee_rules", "required_attachments",
                                       "status", "public", "published_at", "created_at")}
    if db is not None:
        out["open_cases"] = db.scalar(select(func.count()).select_from(Case).where(
            Case.definition_id == d.id, Case.status.in_(OPEN_CASE))) or 0
    return out


def case_out(c: Case, *, internal: bool = True) -> dict:
    now = utcnow()
    overdue = bool(c.stage_due_at and c.status in ("submitted", "in_review") and c.stage_due_at < now)
    stage = next((s for s in c.snapshot["stages"] if s["key"] == c.stage_key), {})
    out = {"id": c.id, "ref": c.ref, "service": {"key": c.snapshot["key"], "version": c.snapshot["version"],
                                                 "name_ar": c.snapshot["name_ar"], "name_en": c.snapshot["name_en"],
                                                 "category": c.snapshot["category"]},
           "status": c.status, "stage": {"key": c.stage_key, "name_ar": stage.get("name_ar"), "name_en": stage.get("name_en"),
                                         "index": c.stage_index, "of": len(c.snapshot["route"])},
           "route": [{"key": s["key"], "name_ar": s.get("name_ar"), "name_en": s.get("name_en")}
                     for s in c.snapshot["stages"] if s["key"] in c.snapshot["route"]],
           "applicant_name": c.applicant_name, "channel": c.channel, "submitted_at": c.submitted_at,
           "stage_due_at": c.stage_due_at, "overdue": overdue, "closed_at": c.closed_at,
           "fees_total": str(c.fees_total), "fees_paid": str(c.fees_paid), "fee_lines": c.snapshot.get("fee_lines", []),
           "form_data": c.form_data, "form_schema": c.snapshot["form_schema"], "decision_note": c.decision_note,
           "required_attachments": c.snapshot.get("required_attachments", [])}
    if internal:
        out.update({"assigned_unit_id": c.assigned_unit_id, "escalation_level": c.escalation_level,
                    "applicant_contact": c.applicant_contact, "district_id": c.district_id,
                    "definition_id": c.definition_id})
    return out


def _can_see(p: Principal, c: Case) -> bool:
    if c.assigned_unit_id and p.can("workflow.read", unit_id=c.assigned_unit_id):
        return True
    owning = c.snapshot.get("stages", [{}])
    return any(p.can("workflow.read", unit_id=s.get("unit_id")) for s in owning if s.get("unit_id"))


def _case(db: Session, p: Principal, case_id: int) -> Case:
    c = db.get(Case, case_id)
    if c is None:
        raise HTTPException(404, "Case not found")
    if not _can_see(p, c):
        raise forbid()
    return c


# ---------------------------------------------------------------- definitions
@router.get("/definitions")
def list_definitions(include_retired: bool = False, db: Session = Depends(get_db),
                     p: Principal = Depends(require("workflow.read", "workflow.design"))):
    q = select(WorkflowDefinition).order_by(WorkflowDefinition.key, WorkflowDefinition.version.desc())
    if not include_retired:
        q = q.where(WorkflowDefinition.status != "retired")
    return [definition_out(d, db) for d in db.scalars(q)]


@router.get("/definitions/{def_id}")
def get_definition(def_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read", "workflow.design"))):
    d = db.get(WorkflowDefinition, def_id)
    if d is None:
        raise HTTPException(404, "Not found")
    out = definition_out(d, db)
    out["problems"] = engine.validate_definition(db, d)
    out["versions"] = [{"id": v.id, "version": v.version, "status": v.status} for v in db.scalars(
        select(WorkflowDefinition).where(WorkflowDefinition.key == d.key).order_by(WorkflowDefinition.version))]
    return out


def _apply(d: WorkflowDefinition, body: DefinitionIn) -> None:
    if body.category not in CATEGORIES:
        raise HTTPException(422, f"category must be one of {CATEGORIES}")
    for k in ("name_ar", "name_en", "category", "description", "owning_unit_id", "form_schema", "stages", "fee_rules",
              "required_attachments", "public"):
        setattr(d, k, getattr(body, k))


@router.post("/definitions", status_code=201)
def create_definition(body: DefinitionIn, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.design"))):
    if not p.can("workflow.design", unit_id=body.owning_unit_id):
        raise forbid("You can only design workflows for units in your scope.")
    if db.scalar(select(WorkflowDefinition.id).where(WorkflowDefinition.key == body.key)):
        raise HTTPException(409, "A workflow with this key exists; create a new version instead.")
    d = WorkflowDefinition(key=body.key, version=1, status="draft", created_by=p.id)
    _apply(d, body)
    db.add(d)
    db.flush()
    audit.record(db, actor=p, action="workflow.create", entity_type="workflow", entity_id=d.id,
                 summary=f"Workflow {d.key} v1 drafted", ip=p.ip)
    db.commit()
    return definition_out(d, db)


@router.put("/definitions/{def_id}")
def update_definition(def_id: int, body: DefinitionIn, db: Session = Depends(get_db),
                      p: Principal = Depends(require("workflow.design"))):
    d = db.get(WorkflowDefinition, def_id)
    if d is None:
        raise HTTPException(404, "Not found")
    if d.status != "draft":
        raise HTTPException(409, "Only drafts can be edited. Create a new version of a published workflow.")
    if body.key != d.key:
        raise HTTPException(422, "The key of a workflow cannot change.")
    if not p.can("workflow.design", unit_id=body.owning_unit_id):
        raise forbid()
    _apply(d, body)
    audit.record(db, actor=p, action="workflow.update", entity_type="workflow", entity_id=d.id,
                 summary=f"Workflow {d.key} v{d.version} edited", ip=p.ip)
    db.commit()
    return definition_out(d, db)


@router.post("/definitions/{def_id}/new-version", status_code=201)
def new_version(def_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.design"))):
    src = db.get(WorkflowDefinition, def_id)
    if src is None:
        raise HTTPException(404, "Not found")
    if db.scalar(select(WorkflowDefinition.id).where(WorkflowDefinition.key == src.key, WorkflowDefinition.status == "draft")):
        raise HTTPException(409, "A draft version already exists for this workflow.")
    latest = db.scalar(select(func.max(WorkflowDefinition.version)).where(WorkflowDefinition.key == src.key))
    d = WorkflowDefinition(key=src.key, version=latest + 1, status="draft", created_by=p.id, name_ar=src.name_ar,
                           name_en=src.name_en, category=src.category, description=src.description,
                           owning_unit_id=src.owning_unit_id, form_schema=src.form_schema, stages=src.stages,
                           fee_rules=src.fee_rules, required_attachments=src.required_attachments, public=src.public)
    db.add(d)
    db.flush()
    audit.record(db, actor=p, action="workflow.version", entity_type="workflow", entity_id=d.id,
                 summary=f"Workflow {d.key} v{d.version} drafted from v{src.version}", ip=p.ip)
    db.commit()
    return definition_out(d, db)


@router.post("/definitions/{def_id}/publish")
def publish(def_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.design"))):
    d = db.get(WorkflowDefinition, def_id)
    if d is None:
        raise HTTPException(404, "Not found")
    if d.status != "draft":
        raise HTTPException(409, f"Workflow is {d.status}.")
    problems = engine.validate_definition(db, d)
    if problems:
        raise HTTPException(422, problems)
    for old in db.scalars(select(WorkflowDefinition).where(WorkflowDefinition.key == d.key,
                                                            WorkflowDefinition.status == "active")):
        old.status = "retired"  # running cases keep their frozen snapshot
    d.status, d.published_by, d.published_at = "active", p.id, utcnow()
    audit.record(db, actor=p, action="workflow.publish", entity_type="workflow", entity_id=d.id,
                 summary=f"Workflow {d.key} v{d.version} published", ip=p.ip)
    db.commit()
    return definition_out(d, db)


@router.post("/definitions/{def_id}/retire")
def retire(def_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.design"))):
    d = db.get(WorkflowDefinition, def_id)
    if d is None:
        raise HTTPException(404, "Not found")
    d.status = "retired"
    audit.record(db, actor=p, action="workflow.retire", entity_type="workflow", entity_id=d.id,
                 summary=f"Workflow {d.key} v{d.version} retired (open cases continue)", ip=p.ip)
    db.commit()
    return definition_out(d, db)


# ---------------------------------------------------------------- cases
@router.get("/cases")
def list_cases(status: str | None = None, overdue: bool = False, definition_key: str | None = None,
               unit_id: int | None = None, q: str | None = None, limit: int = Query(200, le=1000),
               db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read"))):
    scope = p.unit_scope("workflow.read")
    stmt = select(Case).where(Case.assigned_unit_id.in_(scope)).order_by(Case.submitted_at.desc()).limit(limit)
    if status == "open":
        stmt = stmt.where(Case.status.in_(OPEN_CASE))
    elif status:
        stmt = stmt.where(Case.status == status)
    if overdue:
        stmt = stmt.where(Case.status.in_(("submitted", "in_review")), Case.stage_due_at < utcnow())
    if definition_key:
        stmt = stmt.where(Case.snapshot["key"].as_string() == definition_key)
    if unit_id:
        stmt = stmt.where(Case.assigned_unit_id == unit_id)
    if q:
        stmt = stmt.where((Case.ref.ilike(f"%{q}%")) | (Case.applicant_name.ilike(f"%{q}%")))
    return [case_out(c) for c in db.scalars(stmt)]


@router.get("/stats")
def stats(db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read"))):
    scope = p.unit_scope("workflow.read")
    now = utcnow()
    base = select(Case).where(Case.assigned_unit_id.in_(scope))
    rows = db.scalars(base).all()
    by_service: dict[str, dict] = {}
    for c in rows:
        k = c.snapshot["key"]
        s = by_service.setdefault(k, {"key": k, "name_ar": c.snapshot["name_ar"], "name_en": c.snapshot["name_en"],
                                      "open": 0, "overdue": 0, "approved": 0, "rejected": 0, "cycle_days": []})
        if c.status in OPEN_CASE:
            s["open"] += 1
            if c.stage_due_at and c.stage_due_at < now and c.status != "returned":
                s["overdue"] += 1
        elif c.status in ("approved", "rejected"):
            s[c.status] += 1
            if c.closed_at:
                s["cycle_days"].append((c.closed_at - c.submitted_at).total_seconds() / 86400)
    out = []
    for s in by_service.values():
        cd = s.pop("cycle_days")
        s["avg_cycle_days"] = round(sum(cd) / len(cd), 1) if cd else None
        out.append(s)
    return {"services": sorted(out, key=lambda x: -x["open"]),
            "open": sum(s["open"] for s in out), "overdue": sum(s["overdue"] for s in out),
            "escalated": sum(1 for c in rows if c.escalation_level > 0 and c.status in OPEN_CASE)}


@router.get("/cases/{case_id}")
def get_case(case_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read"))):
    c = _case(db, p, case_id)
    out = case_out(c)
    out["events"] = [{"at": e.at, "action": e.action, "stage_key": e.stage_key, "to_stage_key": e.to_stage_key,
                      "note": e.note, "actor_user_id": e.actor_user_id, "by_applicant": e.actor_citizen_id is not None,
                      "internal": not e.visible_to_applicant}
                     for e in db.scalars(select(CaseEvent).where(CaseEvent.case_id == c.id).order_by(CaseEvent.at, CaseEvent.id))]
    out["attachments"] = [{"id": a.id, "kind": a.kind, "filename": a.filename, "size": a.size, "content_type": a.content_type,
                           "created_at": a.created_at} for a in db.scalars(select(CaseAttachment).where(CaseAttachment.case_id == c.id))]
    out["payments"] = [{"ref": x.ref, "amount": str(x.amount), "status": x.status, "provider": x.provider, "paid_at": x.paid_at,
                        "receipt_no": x.receipt_no} for x in db.scalars(select(Payment).where(Payment.case_id == c.id))]
    out["allowed_actions"] = engine.allowed_actions(db, c, p)
    return jsonable(out)


class CounterCaseIn(BaseModel):
    definition_id: int
    applicant_name: str = Field(..., min_length=3)
    applicant_contact: str | None = None
    form_data: dict = {}
    district_id: int | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


@router.post("/cases", status_code=201)
def counter_intake(body: CounterCaseIn, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.process"))):
    d = db.get(WorkflowDefinition, body.definition_id)
    if d is None:
        raise HTTPException(404, "Workflow not found")
    try:
        c = engine.open_case(db, d, applicant_name=body.applicant_name, applicant_contact=body.applicant_contact,
                             form_data=body.form_data, channel="counter", actor_user_id=p.id, district_id=body.district_id,
                             lat=body.lat, lng=body.lng)
    except engine.WorkflowError as e:
        raise _err(e) from None
    db.commit()
    return case_out(c)


class ActIn(BaseModel):
    action: str
    note: str | None = None


@router.post("/cases/{case_id}/act")
def act(case_id: int, body: ActIn, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.process"))):
    c = _case(db, p, case_id)
    try:
        engine.act(db, c, p, body.action, body.note)
    except engine.WorkflowError as e:
        db.rollback()
        raise _err(e) from None
    db.commit()
    return get_case(case_id, db, p)


class ResubmitIn(BaseModel):
    form_data: dict | None = None
    note: str | None = None


@router.post("/cases/{case_id}/resubmit")
def staff_resubmit(case_id: int, body: ResubmitIn, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.process"))):
    c = _case(db, p, case_id)
    if c.channel == "portal":
        raise HTTPException(409, "Portal applications are corrected and resubmitted by the applicant.")
    try:
        engine.resubmit(db, c, body.form_data, actor_user_id=p.id, note=body.note)
    except engine.WorkflowError as e:
        raise _err(e) from None
    db.commit()
    return get_case(case_id, db, p)


@router.post("/cases/{case_id}/attachments", status_code=201)
async def upload_attachment(case_id: int, kind: str = Form("other"), file: UploadFile = File(...),
                            db: Session = Depends(get_db), p: Principal = Depends(require("workflow.process"))):
    c = _case(db, p, case_id)
    data = await file.read()
    ctype = files.check_upload(data)
    key, digest = files.store(data, "cases")
    a = CaseAttachment(case_id=c.id, kind=kind[:40], filename=files.safe_name(file.filename or "file"), content_type=ctype,
                       size=len(data), sha256=digest, storage_key=key, uploaded_by_user_id=p.id)
    db.add(a)
    db.flush()
    audit.record(db, actor=p, action="case.attach", entity_type="case", entity_id=c.id,
                 summary=f"{c.ref}: attachment {a.filename} ({kind})", data={"sha256": digest}, ip=p.ip)
    db.commit()
    return {"id": a.id, "kind": a.kind, "filename": a.filename, "size": a.size}


@router.get("/attachments/{att_id}")
def download_attachment(att_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read"))):
    a = db.get(CaseAttachment, att_id)
    if a is None:
        raise HTTPException(404, "Not found")
    _case(db, p, a.case_id)
    return Response(files.load(a.storage_key), media_type=a.content_type,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{a.filename}"})


class CounterPaymentIn(BaseModel):
    amount: Decimal = Field(..., gt=0)
    receipt_no: str = Field(..., min_length=3)


@router.post("/cases/{case_id}/payments", status_code=201)
def record_counter_payment(case_id: int, body: CounterPaymentIn, db: Session = Depends(get_db),
                           p: Principal = Depends(require("workflow.process"))):
    c = _case(db, p, case_id)
    if c.fees_paid + body.amount > c.fees_total:
        raise HTTPException(422, "Payment exceeds the outstanding fees.")
    pay = Payment(ref=f"PAY-{secrets.token_hex(5).upper()}", case_id=c.id, amount=body.amount, provider="counter",
                  status="paid", receipt_no=body.receipt_no, paid_at=utcnow())
    db.add(pay)
    c.fees_paid += body.amount
    db.add(CaseEvent(case_id=c.id, actor_user_id=p.id, action="pay", stage_key=c.stage_key, note=f"{body.amount} (counter)"))
    audit.record(db, actor=p, action="case.payment", entity_type="case", entity_id=c.id,
                 summary=f"{c.ref}: counter payment {body.amount} receipt {body.receipt_no}", ip=p.ip)
    db.commit()
    return {"ref": pay.ref, "fees_paid": str(c.fees_paid)}


@router.get("/overdue-forecast")
def due_soon(hours: int = Query(48, le=24 * 14), db: Session = Depends(get_db), p: Principal = Depends(require("workflow.read"))):
    scope = p.unit_scope("workflow.read")
    now = utcnow()
    rows = db.scalars(select(Case).where(Case.assigned_unit_id.in_(scope), Case.status.in_(("submitted", "in_review")),
                                         Case.stage_due_at.between(now, now + timedelta(hours=hours)))
                      .order_by(Case.stage_due_at)).all()
    return [case_out(c) for c in rows]
