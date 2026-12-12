"""HR operations: leave, attendance, evaluations, recruitment and payroll.

Separation of duties: a leave request or payroll run cannot be approved by the person who raised it.
Salaries and payroll figures need `hr.sensitive.read` (or the payroll permissions).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.core.models import GovernmentProfile
from app.db import get_db, utcnow
from app.finance.models import BudgetLine, MonthlySpend
from app.hr.models import (
    LEAVE_TYPES,
    Applicant,
    AttendanceRecord,
    Employee,
    EmploymentHistory,
    Evaluation,
    LeaveRequest,
    PayrollLine,
    PayrollRun,
    Position,
    Vacancy,
)

router = APIRouter(prefix="/api/hr", tags=["hr operations"], dependencies=[Depends(require_module("hr"))])
DEFAULT_RULES = {"annual_leave_days": 30, "housing_pct": 25, "transport_fixed": 500, "social_insurance_pct": 9.75,
                 "absence_deduction": "basic/30 per absent day"}
Q2 = Decimal("0.01")


def rules(db: Session) -> dict:
    prof = db.scalar(select(GovernmentProfile))
    return {**DEFAULT_RULES, **((prof.settings or {}).get("hr", {}) if prof else {})}


def _emp(db: Session, p: Principal, emp_id: int, perm: str) -> Employee:
    e = db.get(Employee, emp_id)
    if e is None:
        raise HTTPException(404, "Employee not found")
    if not p.can(perm, unit_id=e.unit_id):
        raise forbid()
    return e


# ---------------------------------------------------------------- leave
class LeaveIn(BaseModel):
    employee_id: int
    leave_type: str
    start_date: date
    end_date: date
    reason: str | None = None


def leave_out(x: LeaveRequest, e: Employee | None = None) -> dict:
    out = {k: getattr(x, k) for k in ("id", "employee_id", "unit_id", "leave_type", "start_date", "end_date", "days", "reason",
                                       "status", "requested_by", "decided_by", "decided_at", "decision_note", "created_at")}
    if e:
        out["employee_name"] = e.full_name
    return out


def annual_used(db: Session, emp_id: int, year: int) -> int:
    return db.scalar(select(func.coalesce(func.sum(LeaveRequest.days), 0)).where(
        LeaveRequest.employee_id == emp_id, LeaveRequest.leave_type == "annual", LeaveRequest.status == "approved",
        func.extract("year", LeaveRequest.start_date) == year)) or 0


@router.get("/leave")
def list_leave(status: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("hr.read", "hr.manage"))):
    scope = p.unit_scope("hr.read") | p.unit_scope("hr.manage")
    q = select(LeaveRequest, Employee).join(Employee, Employee.id == LeaveRequest.employee_id) \
        .where(LeaveRequest.unit_id.in_(scope)).order_by(LeaveRequest.created_at.desc()).limit(500)
    if status:
        q = q.where(LeaveRequest.status == status)
    return [leave_out(x, e) for x, e in db.execute(q).all()]


@router.post("/leave", status_code=201)
def request_leave(body: LeaveIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.manage"))):
    e = _emp(db, p, body.employee_id, "hr.manage")
    if body.leave_type not in LEAVE_TYPES:
        raise HTTPException(422, f"leave_type must be one of {LEAVE_TYPES}")
    if body.end_date < body.start_date:
        raise HTTPException(422, "end_date is before start_date")
    days = (body.end_date - body.start_date).days + 1
    overlap = db.scalar(select(LeaveRequest.id).where(
        LeaveRequest.employee_id == e.id, LeaveRequest.status.in_(("pending", "approved")),
        LeaveRequest.start_date <= body.end_date, LeaveRequest.end_date >= body.start_date))
    if overlap:
        raise HTTPException(409, "Overlaps another pending or approved leave.")
    if body.leave_type == "annual":
        left = rules(db)["annual_leave_days"] - annual_used(db, e.id, body.start_date.year)
        if days > left:
            raise HTTPException(409, f"Annual leave balance is {left} day(s).")
    x = LeaveRequest(employee_id=e.id, unit_id=e.unit_id, leave_type=body.leave_type, start_date=body.start_date,
                     end_date=body.end_date, days=days, reason=body.reason, requested_by=p.id)
    db.add(x)
    db.flush()
    audit.record(db, actor=p, action="hr.leave_request", entity_type="leave", entity_id=x.id,
                 summary=f"{days}-day {x.leave_type} leave requested for {e.employee_no}", ip=p.ip)
    db.commit()
    return leave_out(x, e)


class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


@router.post("/leave/{leave_id}/decide")
def decide_leave(leave_id: int, body: DecideIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.manage"))):
    x = db.get(LeaveRequest, leave_id)
    if x is None:
        raise HTTPException(404, "Not found")
    if not p.can("hr.manage", unit_id=x.unit_id):
        raise forbid()
    if x.status != "pending":
        raise HTTPException(409, f"Request is {x.status}.")
    if x.requested_by == p.id:
        raise forbid("Separation of duties: you cannot decide a request you raised.")
    if body.approve and x.leave_type == "annual":
        left = rules(db)["annual_leave_days"] - annual_used(db, x.employee_id, x.start_date.year)
        if x.days > left:
            raise HTTPException(409, f"Annual leave balance is now {left} day(s).")
    x.status = "approved" if body.approve else "rejected"
    x.decided_by, x.decided_at, x.decision_note = p.id, utcnow(), body.note
    audit.record(db, actor=p, action=f"hr.leave_{x.status}", entity_type="leave", entity_id=x.id,
                 summary=f"Leave #{x.id} {x.status}", ip=p.ip)
    db.commit()
    return leave_out(x)


@router.get("/employees/{emp_id}/leave-balance")
def balance(emp_id: int, year: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("hr.read", "hr.manage"))):
    e = db.get(Employee, emp_id)
    if e is None or not (p.can("hr.read", unit_id=e.unit_id) or p.can("hr.manage", unit_id=e.unit_id)):
        raise HTTPException(404, "Not found")
    year = year or date.today().year
    ent = rules(db)["annual_leave_days"]
    used = annual_used(db, e.id, year)
    return {"employee_id": e.id, "year": year, "entitlement": ent, "used": used, "remaining": ent - used}


# ---------------------------------------------------------------- attendance
@router.get("/attendance/summary")
def attendance_summary(days: int = Query(30, ge=7, le=365), db: Session = Depends(get_db), p: Principal = Depends(require("hr.read"))):
    scope = p.unit_scope("hr.read")
    since = date.today() - timedelta(days=days)
    rows = db.execute(select(AttendanceRecord.unit_id, AttendanceRecord.status, func.count(), func.sum(AttendanceRecord.minutes_late))
                      .where(AttendanceRecord.day >= since, AttendanceRecord.unit_id.in_(scope))
                      .group_by(AttendanceRecord.unit_id, AttendanceRecord.status)).all()
    units: dict[int, dict] = defaultdict(lambda: {"present": 0, "late": 0, "absent": 0, "leave": 0, "remote": 0, "late_minutes": 0})
    for uid, st, n, late in rows:
        units[uid][st] += n
        units[uid]["late_minutes"] += int(late or 0)
    out = []
    for uid, u in units.items():
        work = u["present"] + u["late"] + u["absent"] + u["remote"]
        out.append({"unit_id": uid, **u, "attendance_rate": round((work - u["absent"]) / work, 3) if work else None,
                    "punctuality_rate": round((u["present"] + u["remote"]) / (work - u["absent"]), 3) if work - u["absent"] else None})
    return {"days": days, "units": sorted(out, key=lambda x: x["attendance_rate"] or 1)}


# ---------------------------------------------------------------- evaluations
class EvaluationIn(BaseModel):
    employee_id: int
    period: str = Field(..., pattern=r"^\d{4}(-H[12])?$")
    goals: list[dict] = []
    score: Decimal | None = Field(None, ge=1, le=5)
    notes: str | None = None
    finalize: bool = False


@router.get("/evaluations")
def evaluations(period: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("hr.read", "hr.manage"))):
    scope = p.unit_scope("hr.read") | p.unit_scope("hr.manage")
    q = select(Evaluation, Employee).join(Employee, Employee.id == Evaluation.employee_id).where(Evaluation.unit_id.in_(scope))
    if period:
        q = q.where(Evaluation.period == period)
    rows = db.execute(q).all()
    dist = defaultdict(int)
    for ev, _ in rows:
        if ev.status == "final":
            dist[int(ev.score.to_integral_value(rounding=ROUND_HALF_UP))] += 1
    return {"items": [{"id": ev.id, "employee_id": e.id, "employee_name": e.full_name, "unit_id": ev.unit_id, "period": ev.period,
                       "score": str(ev.score), "status": ev.status, "goals": ev.goals, "notes": ev.notes} for ev, e in rows],
            "distribution": {str(k): dist.get(k, 0) for k in range(1, 6)}}


@router.post("/evaluations", status_code=201)
def save_evaluation(body: EvaluationIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.manage"))):
    e = _emp(db, p, body.employee_id, "hr.manage")
    score = body.score
    if body.goals:
        tw = sum(Decimal(str(g.get("weight", 0))) for g in body.goals)
        if tw <= 0:
            raise HTTPException(422, "goal weights must sum to more than zero")
        score = sum(Decimal(str(g.get("weight", 0))) * Decimal(str(g.get("score", 0))) for g in body.goals) / tw
    if score is None:
        raise HTTPException(422, "Provide a score or weighted goals.")
    ev = db.scalar(select(Evaluation).where(Evaluation.employee_id == e.id, Evaluation.period == body.period))
    if ev and ev.status == "final":
        raise HTTPException(409, "This evaluation is final.")
    if ev is None:
        ev = Evaluation(employee_id=e.id, unit_id=e.unit_id, period=body.period, score=score)
        db.add(ev)
    ev.goals, ev.notes, ev.score, ev.evaluator_id = body.goals, body.notes, Decimal(score).quantize(Q2), p.id
    ev.status = "final" if body.finalize else "draft"
    db.flush()
    audit.record(db, actor=p, action="hr.evaluation", entity_type="evaluation", entity_id=ev.id,
                 summary=f"Evaluation {e.employee_no} {body.period} ({ev.status})", ip=p.ip)
    db.commit()
    return {"id": ev.id, "score": str(ev.score), "status": ev.status}


# ---------------------------------------------------------------- recruitment
class VacancyIn(BaseModel):
    position_id: int
    requirements: str | None = None
    salary_offer: Decimal | None = Field(None, gt=0)
    closes_on: date | None = None


@router.get("/vacancies")
def vacancies(db: Session = Depends(get_db), p: Principal = Depends(require("hr.read", "hr.recruit"))):
    scope = p.unit_scope("hr.read") | p.unit_scope("hr.recruit")
    out = []
    for v in db.scalars(select(Vacancy).where(Vacancy.unit_id.in_(scope)).order_by(Vacancy.created_at.desc())):
        apps = db.scalars(select(Applicant).where(Applicant.vacancy_id == v.id)).all()
        out.append({k: getattr(v, k) for k in ("id", "ref", "position_id", "unit_id", "title_ar", "title_en", "requirements",
                                               "status", "closes_on", "created_at")}
                   | {"applicants": [{"id": a.id, "full_name": a.full_name, "stage": a.stage, "score": str(a.score or "")}
                                     for a in apps]})
    return out


@router.post("/vacancies", status_code=201)
def open_vacancy(body: VacancyIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.recruit"))):
    pos = db.get(Position, body.position_id)
    if pos is None or not p.can("hr.recruit", unit_id=pos.unit_id):
        raise HTTPException(404, "Position not found")
    if pos.status != "vacant":
        raise HTTPException(409, f"Position is {pos.status}; only vacant positions can be advertised.")
    if db.scalar(select(Vacancy.id).where(Vacancy.position_id == pos.id, Vacancy.status == "open")):
        raise HTTPException(409, "This position already has an open vacancy.")
    n = len(db.scalars(select(Vacancy.id)).all()) + 1
    v = Vacancy(ref=f"VAC-{utcnow():%Y}-{n:03d}", position_id=pos.id, unit_id=pos.unit_id, title_ar=pos.title_ar,
                title_en=pos.title_en, requirements=body.requirements, salary_offer=body.salary_offer,
                closes_on=body.closes_on, created_by=p.id)
    db.add(v)
    db.flush()
    audit.record(db, actor=p, action="hr.vacancy", entity_type="vacancy", entity_id=v.id, summary=f"{v.ref} opened", ip=p.ip)
    db.commit()
    return {"id": v.id, "ref": v.ref}


class ApplicantIn(BaseModel):
    full_name: str = Field(..., min_length=3)
    contact: str | None = None


@router.post("/vacancies/{vid}/applicants", status_code=201)
def add_applicant(vid: int, body: ApplicantIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.recruit"))):
    v = db.get(Vacancy, vid)
    if v is None or not p.can("hr.recruit", unit_id=v.unit_id):
        raise HTTPException(404, "Not found")
    if v.status != "open":
        raise HTTPException(409, "Vacancy is not open.")
    a = Applicant(vacancy_id=v.id, full_name=body.full_name, contact=body.contact)
    db.add(a)
    db.commit()
    return {"id": a.id}


class StageIn(BaseModel):
    stage: str = Field(..., pattern="^(screening|interview|offer|hired|rejected)$")
    score: Decimal | None = Field(None, ge=0, le=100)
    notes: str | None = None


@router.post("/applicants/{aid}/stage")
def move_applicant(aid: int, body: StageIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.recruit"))):
    a = db.get(Applicant, aid)
    v = db.get(Vacancy, a.vacancy_id) if a else None
    if a is None or not p.can("hr.recruit", unit_id=v.unit_id):
        raise HTTPException(404, "Not found")
    if a.stage in ("hired", "rejected"):
        raise HTTPException(409, f"Applicant is {a.stage}.")
    a.stage = body.stage
    if body.score is not None:
        a.score = body.score
    if body.notes:
        a.notes = body.notes
    if body.stage == "hired":
        pos = db.get(Position, v.position_id)
        if pos.status != "vacant":
            raise HTTPException(409, "The position is no longer vacant.")
        if v.salary_offer is None:
            raise HTTPException(422, "Set a salary offer on the vacancy before hiring.")
        n = (db.scalar(select(func.count()).select_from(Employee)) or 0) + 1
        e = Employee(employee_no=f"E{utcnow():%y}{n:05d}", full_name=a.full_name, position_id=pos.id, unit_id=pos.unit_id,
                     monthly_salary=v.salary_offer, hire_date=date.today(), status="active")
        db.add(e)
        db.flush()
        db.add(EmploymentHistory(employee_id=e.id, to_unit_id=pos.unit_id, to_position_id=pos.id, reason=f"Hired via {v.ref}"))
        pos.status, v.status, a.employee_id = "filled", "filled", e.id
        for other in db.scalars(select(Applicant).where(Applicant.vacancy_id == v.id, Applicant.id != a.id,
                                                        Applicant.stage.not_in(("hired", "rejected")))):
            other.stage = "rejected"
    audit.record(db, actor=p, action="hr.applicant_stage", entity_type="applicant", entity_id=a.id,
                 summary=f"Applicant #{a.id} -> {a.stage} ({v.ref})", ip=p.ip)
    db.commit()
    return {"id": a.id, "stage": a.stage, "employee_id": a.employee_id}


# ---------------------------------------------------------------- payroll
def _run_out(r: PayrollRun, lines: bool, db: Session) -> dict:
    out = {k: getattr(r, k) for k in ("id", "period", "status", "employees", "prepared_by", "approved_by", "posted_at", "rules")}
    out.update({k: str(getattr(r, k)) for k in ("total_gross", "total_deductions", "total_net")})
    by_unit = db.execute(select(PayrollLine.unit_id, func.count(), func.sum(PayrollLine.net)).where(PayrollLine.run_id == r.id)
                         .group_by(PayrollLine.unit_id)).all()
    out["by_unit"] = [{"unit_id": u, "employees": n, "net": str(t)} for u, n, t in by_unit]
    if lines:
        out["lines"] = [{"employee_id": x.employee_id, "unit_id": x.unit_id, "basic": str(x.basic), "allowances": str(x.allowances),
                         "deductions": str(x.deductions), "net": str(x.net), "detail": x.detail}
                        for x in db.scalars(select(PayrollLine).where(PayrollLine.run_id == r.id))]
    return out


@router.get("/payroll")
def payroll_runs(db: Session = Depends(get_db), p: Principal = Depends(require("hr.payroll.prepare", "hr.payroll.approve"))):
    return [_run_out(r, False, db) for r in db.scalars(select(PayrollRun).order_by(PayrollRun.period.desc()))]


@router.get("/payroll/{run_id}")
def payroll_run(run_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("hr.payroll.prepare", "hr.payroll.approve"))):
    r = db.get(PayrollRun, run_id)
    if r is None:
        raise HTTPException(404, "Not found")
    return _run_out(r, True, db)


class PrepareIn(BaseModel):
    period: str = Field(..., pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


@router.post("/payroll", status_code=201)
def prepare(body: PrepareIn, db: Session = Depends(get_db), p: Principal = Depends(require("hr.payroll.prepare"))):
    if not p.has_global("hr.payroll.prepare"):
        raise forbid("Payroll is prepared government-wide.")
    existing = db.scalar(select(PayrollRun).where(PayrollRun.period == body.period))
    if existing and existing.status != "draft":
        raise HTTPException(409, f"Payroll {body.period} is {existing.status}.")
    if existing:
        db.delete(existing)
        db.flush()
    rl = rules(db)
    y, m = map(int, body.period.split("-"))
    start = date(y, m, 1)
    end = (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)
    absences = dict(db.execute(select(AttendanceRecord.employee_id, func.count()).where(
        AttendanceRecord.status == "absent", AttendanceRecord.day.between(start, end)).group_by(AttendanceRecord.employee_id)).all())
    unpaid = dict(db.execute(select(LeaveRequest.employee_id, func.sum(LeaveRequest.days)).where(
        LeaveRequest.leave_type == "unpaid", LeaveRequest.status == "approved",
        LeaveRequest.start_date <= end, LeaveRequest.end_date >= start).group_by(LeaveRequest.employee_id)).all())
    r = PayrollRun(period=body.period, status="draft", rules=rl, prepared_by=p.id)
    db.add(r)
    db.flush()
    tg = td = tn = Decimal(0)
    n = 0
    for e in db.scalars(select(Employee).where(Employee.status == "active", Employee.employer_company_id.is_(None))):
        basic = e.monthly_salary
        housing = (basic * Decimal(str(rl["housing_pct"])) / 100).quantize(Q2)
        transport = Decimal(str(rl["transport_fixed"]))
        gross = basic + housing + transport
        days_off = int(absences.get(e.id, 0)) + int(unpaid.get(e.id, 0) or 0)
        absence_ded = (basic / 30 * days_off).quantize(Q2)
        insurance = (basic * Decimal(str(rl["social_insurance_pct"])) / 100).quantize(Q2)
        ded = absence_ded + insurance
        net = gross - ded
        db.add(PayrollLine(run_id=r.id, employee_id=e.id, unit_id=e.unit_id, basic=basic, allowances=housing + transport,
                           deductions=ded, net=net, detail={"housing": str(housing), "transport": str(transport),
                                                            "absence_days": days_off, "absence": str(absence_ded),
                                                            "social_insurance": str(insurance)}))
        tg, td, tn, n = tg + gross, td + ded, tn + net, n + 1
    r.total_gross, r.total_deductions, r.total_net, r.employees = tg, td, tn, n
    audit.record(db, actor=p, action="payroll.prepare", entity_type="payroll", entity_id=r.id,
                 summary=f"Payroll {r.period} prepared: {n} employees, net {tn}", sensitive=True, ip=p.ip)
    db.commit()
    return _run_out(r, False, db)


@router.post("/payroll/{run_id}/approve")
def approve(run_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("hr.payroll.approve"))):
    r = db.get(PayrollRun, run_id)
    if r is None:
        raise HTTPException(404, "Not found")
    if r.status != "draft":
        raise HTTPException(409, f"Payroll is {r.status}.")
    if r.prepared_by == p.id:
        raise forbid("Separation of duties: the preparer cannot approve the payroll.")
    r.status, r.approved_by = "approved", p.id
    audit.record(db, actor=p, action="payroll.approve", entity_type="payroll", entity_id=r.id,
                 summary=f"Payroll {r.period} approved", approved_by=p.id, sensitive=True, ip=p.ip)
    db.commit()
    return _run_out(r, False, db)


@router.post("/payroll/{run_id}/post")
def post(run_id: int, db: Session = Depends(get_db), p: Principal = Depends(require("hr.payroll.prepare", "hr.payroll.approve"))):
    """Charge each unit's payroll budget line and record the month's spend."""
    r = db.get(PayrollRun, run_id)
    if r is None:
        raise HTTPException(404, "Not found")
    if r.status != "approved":
        raise HTTPException(409, "Only approved payrolls can be posted.")
    y, m = map(int, r.period.split("-"))
    warnings = []
    for unit_id, total in db.execute(select(PayrollLine.unit_id, func.sum(PayrollLine.basic + PayrollLine.allowances))
                                     .where(PayrollLine.run_id == r.id).group_by(PayrollLine.unit_id)).all():
        line = db.scalar(select(BudgetLine).where(BudgetLine.unit_id == unit_id, BudgetLine.year == y,
                                                  BudgetLine.category == "payroll", BudgetLine.status == "active"))
        if line is None:
            warnings.append(f"unit #{unit_id}: no active payroll budget line for {y}; spend not charged")
            continue
        line.spent += total
        db.add(MonthlySpend(line_id=line.id, month=date(y, m, 1), amount=total))
        if line.spent + line.committed > line.allocated - line.transferred_out:
            warnings.append(f"unit #{unit_id}: payroll line is over its allocation")
    r.status, r.posted_at = "posted", utcnow()
    audit.record(db, actor=p, action="payroll.post", entity_type="payroll", entity_id=r.id,
                 summary=f"Payroll {r.period} posted to budget", data={"warnings": warnings}, sensitive=True, ip=p.ip)
    db.commit()
    return {**_run_out(r, False, db), "warnings": warnings}
