"""Citizen portal API: accounts, service requests, applications (cases), payments, appointments, violations.

Citizens are a separate population from staff: their own table, cookie (`lgos_citizen`), CSRF cookie
(`lgos_ccsrf`) and session store. A citizen session can never satisfy a staff endpoint and vice versa.
Every query is filtered to the signed-in citizen's own records.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import audit, files, ratelimit
from app.core.deps import CSRF_HEADER, SAFE_METHODS, client_ip, enabled_modules
from app.core.models import FiscalYear, GovernmentProfile
from app.core.security import hash_password, new_token, password_problems, token_hash, tokens_equal, verify_password
from app.db import get_db, jsonable, utcnow
from app.finance.models import Revenue
from app.geo import district_at, ewkt
from app.ops.models import ServiceRequest, ServiceType, Violation
from app.portal.models import Appointment, AppointmentSlot, Citizen, CitizenSession, Payment
from app.portal.payments import gateway
from app.workflow import engine
from app.workflow.api import case_out
from app.workflow.models import Case, CaseAttachment, CaseEvent, WorkflowDefinition

COOKIE = "lgos_citizen"
CSRF_COOKIE = "lgos_ccsrf"


def _portal_on(db: Session = Depends(get_db)) -> None:
    if not get_settings().portal_enabled or "portal" not in enabled_modules(db):
        raise HTTPException(404, "The citizen portal is not enabled.")


router = APIRouter(prefix="/api/portal", tags=["citizen portal"], dependencies=[Depends(_portal_on)])


# ---------------------------------------------------------------- session
def current_citizen(request: Request, db: Session = Depends(get_db)) -> Citizen:
    tok = request.cookies.get(COOKIE)
    s = db.scalar(select(CitizenSession).where(CitizenSession.token_hash == token_hash(tok or ""))) if tok else None
    now = utcnow()
    if s is None or s.revoked_at or s.expires_at <= now or now - s.last_seen_at > timedelta(minutes=60):
        raise HTTPException(401, "Please sign in.")
    if request.method not in SAFE_METHODS:
        h = request.headers.get(CSRF_HEADER, "")
        if not h or not tokens_equal(token_hash(h), s.csrf_hash):
            raise HTTPException(403, "CSRF token missing or invalid.")
    c = db.get(Citizen, s.citizen_id)
    if c is None or not c.is_active:
        raise HTTPException(401, "Account disabled.")
    if (now - s.last_seen_at).total_seconds() > 30:
        s.last_seen_at = now
        db.commit()
    return c


def _start_session(db: Session, c: Citizen, response: Response) -> str:
    st = get_settings()
    tok, csrf = new_token(), new_token()
    now = utcnow()
    db.add(CitizenSession(citizen_id=c.id, token_hash=token_hash(tok), csrf_hash=token_hash(csrf), created_at=now,
                          last_seen_at=now, expires_at=now + timedelta(hours=st.citizen_session_hours)))
    age = st.citizen_session_hours * 3600
    response.set_cookie(COOKIE, tok, httponly=True, secure=st.cookie_secure, samesite="strict", max_age=age, path="/api/portal")
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=st.cookie_secure, samesite="strict", max_age=age, path="/")
    return csrf


def national_id_hash(nid: str) -> str:
    key = (get_settings().secret_key or "lgos-dev-pepper").encode()
    return hmac.new(key, nid.strip().encode(), hashlib.sha256).hexdigest()


def citizen_out(c: Citizen) -> dict:
    return {"id": c.id, "email": c.email, "full_name": c.full_name, "phone": c.phone, "locale": c.locale,
            "has_national_id": c.national_id_hash is not None}


EMAIL = r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$"


class RegisterIn(BaseModel):
    email: str = Field(..., pattern=EMAIL, max_length=200)
    full_name: str = Field(..., min_length=3, max_length=200)
    phone: str | None = Field(None, max_length=30)
    password: str
    national_id: str | None = Field(None, pattern=r"^[0-9]{6,20}$")


class LoginIn(BaseModel):
    email: str = Field(..., max_length=200)
    password: str


@router.get("/info")
def info(db: Session = Depends(get_db)):
    prof = db.scalar(select(GovernmentProfile))
    defs = db.scalars(select(WorkflowDefinition).where(WorkflowDefinition.status == "active",
                                                       WorkflowDefinition.public.is_(True))
                      .order_by(WorkflowDefinition.category, WorkflowDefinition.name_en)).all()
    types = db.scalars(select(ServiceType).where(ServiceType.public.is_(True)).order_by(ServiceType.name_en)).all()
    return jsonable({
        "government": {"name_ar": prof.name_ar, "name_en": prof.name_en, "is_demo": prof.is_demo,
                       "currency": prof.currency} if prof else None,
        "payment_provider": get_settings().payment_provider,
        "map": {"url": get_settings().map_tile_url, "attribution": get_settings().map_tile_attribution},
        "applications": [{"id": d.id, "key": d.key, "name_ar": d.name_ar, "name_en": d.name_en, "category": d.category,
                          "description": d.description, "form_schema": d.form_schema,
                          "required_attachments": d.required_attachments,
                          "fee_rules": d.fee_rules, "stages": len(d.stages),
                          "sla_days": sum(int(s.get("sla_days", 0)) for s in d.stages if not s.get("when"))} for d in defs],
        "request_types": [{"id": t.id, "key": t.key, "name_ar": t.name_ar, "name_en": t.name_en, "sla_days": t.sla_days}
                          for t in types],
        "modules": sorted(enabled_modules(db) & {"judiciary", "oversight", "analytics"}),
    })


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ratelimit.hit(f"citizen-register:{client_ip(request)}", 5)
    problems = password_problems(body.password, get_settings().password_min_length, body.email.split("@")[0])
    if problems:
        raise HTTPException(422, {"password": problems})
    if db.scalar(select(Citizen.id).where(func.lower(Citizen.email) == body.email.lower())):
        raise HTTPException(409, "An account with this email already exists.")
    c = Citizen(email=body.email.lower(), full_name=body.full_name, phone=body.phone, password_hash=hash_password(body.password),
                national_id_hash=national_id_hash(body.national_id) if body.national_id else None)
    db.add(c)
    db.flush()
    csrf = _start_session(db, c, response)
    db.commit()
    return {"citizen": citizen_out(c), "csrf_token": csrf}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    st = get_settings()
    ratelimit.hit(f"citizen-login:{client_ip(request)}", st.login_rate_per_minute)
    ratelimit.hit(f"citizen-login-user:{body.email.lower()}", st.login_rate_per_minute)
    c = db.scalar(select(Citizen).where(func.lower(Citizen.email) == body.email.lower()))
    now = utcnow()
    if c and c.locked_until and c.locked_until > now:
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after failed attempts.")
    if not verify_password(body.password, c.password_hash if c else None) or not c or not c.is_active:
        if c:
            c.failed_logins += 1
            if c.failed_logins >= st.max_failed_logins:
                c.locked_until, c.failed_logins = now + timedelta(minutes=st.lockout_minutes), 0
            db.commit()
        raise HTTPException(401, "Incorrect email or password.")
    c.failed_logins, c.locked_until = 0, None
    csrf = _start_session(db, c, response)
    db.commit()
    return {"citizen": citizen_out(c), "csrf_token": csrf}


@router.post("/logout")
def logout(request: Request, response: Response, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    s = db.scalar(select(CitizenSession).where(CitizenSession.token_hash == token_hash(request.cookies.get(COOKIE, ""))))
    if s:
        s.revoked_at = utcnow()
    db.commit()
    response.delete_cookie(COOKIE, path="/api/portal")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    open_cases = db.scalar(select(func.count()).select_from(Case).where(Case.applicant_citizen_id == c.id,
                                                                         Case.status.in_(("submitted", "in_review", "returned"))))
    returned = db.scalar(select(func.count()).select_from(Case).where(Case.applicant_citizen_id == c.id, Case.status == "returned"))
    return {"citizen": citizen_out(c), "open_cases": open_cases, "action_needed": returned}


# ---------------------------------------------------------------- service requests / complaints
class RequestIn(BaseModel):
    type_id: int
    kind: str = Field("request", pattern="^(request|complaint|report)$")
    description: str = Field(..., min_length=5, max_length=4000)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


def _request_out(r: ServiceRequest, t: ServiceType | None) -> dict:
    return {"id": r.id, "ref": r.ref, "kind": r.kind, "status": r.status, "description": r.description,
            "type": {"id": t.id, "name_ar": t.name_ar, "name_en": t.name_en} if t else None,
            "created_at": r.created_at, "due_at": r.due_at, "closed_at": r.closed_at, "satisfaction": r.satisfaction}


@router.post("/requests", status_code=201)
def file_request(body: RequestIn, request: Request, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    ratelimit.hit(f"citizen-request:{c.id}", 10)
    t = db.get(ServiceType, body.type_id)
    if t is None or not t.public:
        raise HTTPException(404, "Unknown service.")
    now = utcnow()
    n = (db.scalar(select(func.count()).select_from(ServiceRequest)) or 0) + 1
    r = ServiceRequest(ref=f"SR-P{now:%y}-{n:06d}", type_id=t.id, kind=body.kind, status="open", unit_id=t.owning_unit_id,
                       district_id=district_at(db, body.lat, body.lng), description=body.description,
                       due_at=now + timedelta(days=t.sla_days), channel="portal", citizen_id=c.id,
                       geom=ewkt(body.lat, body.lng))
    db.add(r)
    db.flush()
    audit.record(db, action="portal.request", entity_type="service_request", entity_id=r.id,
                 summary=f"Citizen filed {r.ref} ({t.key})")
    db.commit()
    return _request_out(r, t)


@router.get("/requests")
def my_requests(c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    rows = db.execute(select(ServiceRequest, ServiceType).join(ServiceType, ServiceType.id == ServiceRequest.type_id)
                      .where(ServiceRequest.citizen_id == c.id).order_by(ServiceRequest.created_at.desc())).all()
    return [_request_out(r, t) for r, t in rows]


class RateIn(BaseModel):
    satisfaction: int = Field(..., ge=1, le=5)


@router.post("/requests/{req_id}/rate")
def rate(req_id: int, body: RateIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    r = db.get(ServiceRequest, req_id)
    if r is None or r.citizen_id != c.id:
        raise HTTPException(404, "Not found")
    if r.status != "closed":
        raise HTTPException(409, "You can rate a request once it is closed.")
    r.satisfaction = body.satisfaction
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- applications (cases)
class ApplyIn(BaseModel):
    definition_id: int
    form_data: dict = {}
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)


def _my_case(db: Session, c: Citizen, case_id: int) -> Case:
    k = db.get(Case, case_id)
    if k is None or k.applicant_citizen_id != c.id:
        raise HTTPException(404, "Not found")
    return k


def _citizen_case(db: Session, k: Case) -> dict:
    out = case_out(k, internal=False)
    out["events"] = [{"at": e.at, "action": e.action, "note": e.note if e.action in ("return", "reject", "approve", "pay") else None,
                      "stage_key": e.stage_key}
                     for e in db.scalars(select(CaseEvent).where(CaseEvent.case_id == k.id, CaseEvent.visible_to_applicant.is_(True))
                                         .order_by(CaseEvent.at, CaseEvent.id))]
    out["attachments"] = [{"id": a.id, "kind": a.kind, "filename": a.filename, "size": a.size}
                          for a in db.scalars(select(CaseAttachment).where(CaseAttachment.case_id == k.id))]
    out["payments"] = [{"ref": p.ref, "amount": str(p.amount), "status": p.status, "receipt_no": p.receipt_no,
                        "paid_at": p.paid_at, "provider": p.provider}
                       for p in db.scalars(select(Payment).where(Payment.case_id == k.id))]
    return jsonable(out)


@router.post("/cases", status_code=201)
def apply(body: ApplyIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    ratelimit.hit(f"citizen-apply:{c.id}", 10)
    d = db.get(WorkflowDefinition, body.definition_id)
    if d is None or not d.public:
        raise HTTPException(404, "Unknown service.")
    try:
        k = engine.open_case(db, d, applicant_name=c.full_name, applicant_contact=c.email, form_data=body.form_data,
                             channel="portal", citizen_id=c.id, district_id=district_at(db, body.lat, body.lng),
                             lat=body.lat, lng=body.lng)
    except engine.WorkflowError as e:
        raise HTTPException(e.status, e.problems) from None
    db.commit()
    return _citizen_case(db, k)


@router.get("/cases")
def my_cases(c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    return jsonable([case_out(k, internal=False) for k in db.scalars(
        select(Case).where(Case.applicant_citizen_id == c.id).order_by(Case.submitted_at.desc()))])


@router.get("/cases/{case_id}")
def my_case(case_id: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    return _citizen_case(db, _my_case(db, c, case_id))


class ResubmitIn(BaseModel):
    form_data: dict | None = None
    note: str | None = Field(None, max_length=2000)


@router.post("/cases/{case_id}/resubmit")
def resubmit(case_id: int, body: ResubmitIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    k = _my_case(db, c, case_id)
    try:
        engine.resubmit(db, k, body.form_data, citizen_id=c.id, note=body.note)
    except engine.WorkflowError as e:
        raise HTTPException(e.status, e.problems) from None
    db.commit()
    return _citizen_case(db, k)


@router.post("/cases/{case_id}/cancel")
def cancel(case_id: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    k = _my_case(db, c, case_id)
    try:
        engine.cancel(db, k, citizen_id=c.id, note="Withdrawn by applicant")
    except engine.WorkflowError as e:
        raise HTTPException(e.status, e.problems) from None
    db.commit()
    return _citizen_case(db, k)


@router.post("/cases/{case_id}/attachments", status_code=201)
async def upload(case_id: int, kind: str = Form("other"), file: UploadFile = File(...),
                 c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    k = _my_case(db, c, case_id)
    if k.status not in ("submitted", "in_review", "returned"):
        raise HTTPException(409, "This application is closed.")
    ratelimit.hit(f"citizen-upload:{c.id}", 20)
    data = await file.read()
    ctype = files.check_upload(data)
    key, digest = files.store(data, "cases")
    a = CaseAttachment(case_id=k.id, kind=kind[:40], filename=files.safe_name(file.filename or "file"), content_type=ctype,
                       size=len(data), sha256=digest, storage_key=key, uploaded_by_citizen_id=c.id)
    db.add(a)
    db.commit()
    return {"id": a.id, "kind": a.kind, "filename": a.filename, "size": a.size}


@router.get("/attachments/{att_id}")
def download(att_id: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    a = db.get(CaseAttachment, att_id)
    if a is None:
        raise HTTPException(404, "Not found")
    _my_case(db, c, a.case_id)
    return Response(files.load(a.storage_key), media_type=a.content_type,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{a.filename}"})


def _post_revenue(db: Session, unit_id: int | None, amount: Decimal, source: str) -> None:
    year = utcnow().year
    if not db.get(FiscalYear, year):
        return
    rev = db.scalar(select(Revenue).where(Revenue.year == year, Revenue.unit_id == unit_id, Revenue.source == source))
    if rev is None:
        rev = Revenue(year=year, unit_id=unit_id, source=source, planned=Decimal(0), actual=Decimal(0))
        db.add(rev)
    rev.actual = (rev.actual or Decimal(0)) + amount


@router.post("/cases/{case_id}/pay")
def pay_case(case_id: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    k = _my_case(db, c, case_id)
    due = k.fees_total - k.fees_paid
    if due <= 0:
        raise HTTPException(409, "Nothing to pay.")
    if k.status in ("rejected", "cancelled"):
        raise HTTPException(409, "This application is closed.")
    res = gateway().charge(due, k.ref, f"Fees for {k.ref}")
    pay = Payment(ref=f"PAY-{secrets.token_hex(5).upper()}", citizen_id=c.id, case_id=k.id, amount=due,
                  provider=gateway().name, status="paid" if res.ok else "failed", receipt_no=res.receipt_no,
                  provider_ref=res.provider_ref, paid_at=utcnow() if res.ok else None)
    db.add(pay)
    if res.ok:
        k.fees_paid += due
        db.add(CaseEvent(case_id=k.id, actor_citizen_id=c.id, action="pay", stage_key=k.stage_key, note=f"{due}"))
        _post_revenue(db, k.snapshot["stages"][0].get("unit_id"), due, "fees")
    audit.record(db, action="portal.payment", entity_type="case", entity_id=k.id,
                 summary=f"{k.ref}: {pay.status} payment {due} via {pay.provider}")
    db.commit()
    return {"payment": {"ref": pay.ref, "status": pay.status, "receipt_no": pay.receipt_no, "amount": str(due),
                        "provider": pay.provider, "message": res.message}, "case": _citizen_case(db, k)}


# ---------------------------------------------------------------- violations (own) - pay or appeal
@router.get("/violations")
def my_violations(c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    rows = db.scalars(select(Violation).where(Violation.violator_citizen_id == c.id).order_by(Violation.created_at.desc()))
    return [{"id": v.id, "ref": v.ref, "kind": v.kind, "status": v.status, "fine_amount": str(v.fine_amount or 0),
             "fine_paid": v.fine_paid, "appeal_status": v.appeal_status, "description": v.description,
             "created_at": v.created_at} for v in rows]


@router.post("/violations/{vid}/pay")
def pay_violation(vid: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    v = db.get(Violation, vid)
    if v is None or v.violator_citizen_id != c.id:
        raise HTTPException(404, "Not found")
    if v.fine_paid or not v.fine_amount:
        raise HTTPException(409, "Nothing to pay.")
    if v.appeal_status in ("pending", "cancelled"):
        raise HTTPException(409, "This fine is under appeal or was cancelled by the court; it cannot be collected.")
    res = gateway().charge(v.fine_amount, v.ref or str(v.id), "Fine")
    pay = Payment(ref=f"PAY-{secrets.token_hex(5).upper()}", citizen_id=c.id, violation_id=v.id, amount=v.fine_amount,
                  provider=gateway().name, status="paid" if res.ok else "failed", receipt_no=res.receipt_no,
                  provider_ref=res.provider_ref, paid_at=utcnow() if res.ok else None, revenue_source="fines")
    db.add(pay)
    if res.ok:
        v.fine_paid = True
        _post_revenue(db, v.unit_id, v.fine_amount, "fines")
    audit.record(db, action="portal.fine_payment", entity_type="violation", entity_id=v.id,
                 summary=f"Fine {v.ref}: {pay.status} {v.fine_amount}")
    db.commit()
    return {"ref": pay.ref, "status": pay.status, "receipt_no": pay.receipt_no, "message": res.message}


class AppealIn(BaseModel):
    grounds: str = Field(..., min_length=20, max_length=4000)


@router.post("/violations/{vid}/appeal", status_code=201)
def appeal(vid: int, body: AppealIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    from app.judiciary.service import file_violation_appeal
    if "judiciary" not in enabled_modules(db):
        raise HTTPException(404, "Appeals are not handled through this platform here.")
    v = db.get(Violation, vid)
    if v is None or v.violator_citizen_id != c.id:
        raise HTTPException(404, "Not found")
    case = file_violation_appeal(db, v, c, body.grounds)
    db.commit()
    return {"court_case_ref": case.ref, "appeal_status": v.appeal_status}


# ---------------------------------------------------------------- appointments
@router.get("/slots")
def slots(unit_id: int | None = None, db: Session = Depends(get_db)):
    now = utcnow()
    q = select(AppointmentSlot).where(AppointmentSlot.starts_at > now, AppointmentSlot.booked < AppointmentSlot.capacity)
    if unit_id:
        q = q.where(AppointmentSlot.unit_id == unit_id)
    return [{"id": s.id, "unit_id": s.unit_id, "label_ar": s.label_ar, "label_en": s.label_en, "starts_at": s.starts_at,
             "ends_at": s.ends_at, "free": s.capacity - s.booked}
            for s in db.scalars(q.order_by(AppointmentSlot.starts_at).limit(200))]


class BookIn(BaseModel):
    slot_id: int
    purpose: str | None = Field(None, max_length=500)
    case_id: int | None = None


@router.post("/appointments", status_code=201)
def book(body: BookIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    s = db.scalar(select(AppointmentSlot).where(AppointmentSlot.id == body.slot_id).with_for_update())
    if s is None or s.starts_at <= utcnow():
        raise HTTPException(404, "Slot not available.")
    if s.booked >= s.capacity:
        raise HTTPException(409, "This slot is fully booked.")
    if body.case_id:
        _my_case(db, c, body.case_id)
    if db.scalar(select(Appointment.id).where(Appointment.slot_id == s.id, Appointment.citizen_id == c.id,
                                              Appointment.status == "booked")):
        raise HTTPException(409, "You already booked this slot.")
    s.booked += 1
    a = Appointment(ref=f"APT-{secrets.token_hex(4).upper()}", slot_id=s.id, citizen_id=c.id, case_id=body.case_id,
                    purpose=body.purpose)
    db.add(a)
    db.commit()
    return {"ref": a.ref, "starts_at": s.starts_at, "label_ar": s.label_ar, "label_en": s.label_en}


@router.get("/appointments")
def my_appointments(c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    rows = db.execute(select(Appointment, AppointmentSlot).join(AppointmentSlot, AppointmentSlot.id == Appointment.slot_id)
                      .where(Appointment.citizen_id == c.id).order_by(AppointmentSlot.starts_at.desc())).all()
    return [{"id": a.id, "ref": a.ref, "status": a.status, "starts_at": s.starts_at, "label_ar": s.label_ar,
             "label_en": s.label_en, "purpose": a.purpose} for a, s in rows]


@router.post("/appointments/{appt_id}/cancel")
def cancel_appointment(appt_id: int, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    a = db.get(Appointment, appt_id)
    if a is None or a.citizen_id != c.id:
        raise HTTPException(404, "Not found")
    if a.status != "booked":
        raise HTTPException(409, f"Appointment is {a.status}.")
    s = db.scalar(select(AppointmentSlot).where(AppointmentSlot.id == a.slot_id).with_for_update())
    a.status = "cancelled"
    s.booked = max(0, s.booked - 1)
    db.commit()
    return {"ok": True}


class ClassifyIn(BaseModel):
    text: str = Field(..., min_length=5, max_length=2000)


@router.post("/classify")
def suggest_type(body: ClassifyIn, c: Citizen = Depends(current_citizen), db: Session = Depends(get_db)):
    """Suggest which service a description belongs to (the citizen chooses; nothing is filed automatically)."""
    if "analytics" not in enabled_modules(db):
        raise HTTPException(404, "Not available.")
    ratelimit.hit(f"citizen-classify:{c.id}", 20)
    from app.analytics.service import classify_request
    s = classify_request(db, body.text)
    db.commit()
    return {"type": s.output.get("type"), "priority": s.output.get("priority"), "confidence": s.output.get("confidence")}
