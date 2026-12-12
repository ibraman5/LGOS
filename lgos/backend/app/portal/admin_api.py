"""Staff-side management of the citizen portal: appointment slots, payments ledger, adoption figures."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, utcnow
from app.ops.models import ServiceRequest
from app.portal.models import Appointment, AppointmentSlot, Citizen, Payment
from app.workflow.models import Case

router = APIRouter(prefix="/api/portal-admin", tags=["citizen portal (staff)"], dependencies=[Depends(require_module("portal"))])


@router.get("/overview")
def overview(db: Session = Depends(get_db), p: Principal = Depends(require("portal.manage"))):
    since = utcnow() - timedelta(days=30)
    paid = db.execute(select(Payment.revenue_source, func.count(), func.sum(Payment.amount)).where(
        Payment.status == "paid", Payment.paid_at >= since).group_by(Payment.revenue_source)).all()
    return {
        "citizens": db.scalar(select(func.count()).select_from(Citizen)) or 0,
        "requests_30d": db.scalar(select(func.count()).select_from(ServiceRequest).where(
            ServiceRequest.channel == "portal", ServiceRequest.created_at >= since)) or 0,
        "applications_30d": db.scalar(select(func.count()).select_from(Case).where(Case.channel == "portal", Case.submitted_at >= since)) or 0,
        "digital_share_30d": _digital_share(db, since),
        "payments_30d": [{"source": s, "count": n, "amount": str(a or 0)} for s, n, a in paid],
        "appointments_upcoming": db.scalar(select(func.count()).select_from(Appointment).join(
            AppointmentSlot, AppointmentSlot.id == Appointment.slot_id).where(Appointment.status == "booked",
                                                                                AppointmentSlot.starts_at > utcnow())) or 0,
        "payment_provider": "simulated (no money moves)",
    }


def _digital_share(db: Session, since) -> float | None:
    total = db.scalar(select(func.count()).select_from(Case).where(Case.submitted_at >= since)) or 0
    portal = db.scalar(select(func.count()).select_from(Case).where(Case.submitted_at >= since, Case.channel == "portal")) or 0
    return round(portal / total, 3) if total else None


class SlotsIn(BaseModel):
    unit_id: int
    label_ar: str = Field(..., min_length=3)
    label_en: str = Field(..., min_length=3)
    first_start: datetime
    count: int = Field(8, ge=1, le=200)
    minutes: int = Field(30, ge=5, le=240)
    capacity: int = Field(1, ge=1, le=50)


@router.post("/slots", status_code=201)
def create_slots(body: SlotsIn, db: Session = Depends(get_db), p: Principal = Depends(require("portal.manage"))):
    if not p.can("portal.manage", unit_id=body.unit_id):
        raise forbid()
    for i in range(body.count):
        st = body.first_start + timedelta(minutes=body.minutes * i)
        db.add(AppointmentSlot(unit_id=body.unit_id, label_ar=body.label_ar, label_en=body.label_en, starts_at=st,
                               ends_at=st + timedelta(minutes=body.minutes), capacity=body.capacity))
    audit.record(db, actor=p, action="portal.slots", entity_type="org_unit", entity_id=body.unit_id,
                 summary=f"{body.count} appointment slot(s) opened", ip=p.ip)
    db.commit()
    return {"created": body.count}


@router.get("/appointments")
def appointments(db: Session = Depends(get_db), p: Principal = Depends(require("portal.manage"))):
    scope = p.unit_scope("portal.manage")
    rows = db.execute(select(Appointment, AppointmentSlot, Citizen).join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
                      .join(Citizen, Citizen.id == Appointment.citizen_id)
                      .where(AppointmentSlot.unit_id.in_(scope), AppointmentSlot.starts_at > utcnow() - timedelta(days=1))
                      .order_by(AppointmentSlot.starts_at)).all()
    return [{"id": a.id, "ref": a.ref, "status": a.status, "starts_at": s.starts_at, "unit_id": s.unit_id, "label_en": s.label_en,
             "label_ar": s.label_ar, "citizen": c.full_name, "purpose": a.purpose} for a, s, c in rows]


class AttendIn(BaseModel):
    status: str = Field(..., pattern="^(attended|no_show)$")


@router.post("/appointments/{aid}")
def mark(aid: int, body: AttendIn, db: Session = Depends(get_db), p: Principal = Depends(require("portal.manage"))):
    a = db.get(Appointment, aid)
    s = db.get(AppointmentSlot, a.slot_id) if a else None
    if a is None or not p.can("portal.manage", unit_id=s.unit_id):
        raise HTTPException(404, "Not found")
    a.status = body.status
    db.commit()
    return {"ok": True}


@router.get("/payments")
def payments(db: Session = Depends(get_db), p: Principal = Depends(require("portal.manage", "finance.read"))):
    rows = db.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(300)).all()
    return {"items": [{"ref": x.ref, "amount": str(x.amount), "status": x.status, "provider": x.provider, "source": x.revenue_source,
                       "case_id": x.case_id, "violation_id": x.violation_id, "receipt_no": x.receipt_no, "paid_at": x.paid_at}
                      for x in rows],
            "total_paid": str(sum((x.amount for x in rows if x.status == "paid"), Decimal(0)))}
