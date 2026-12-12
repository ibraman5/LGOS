"""Positions, employees and the employment history that survives every restructuring."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow


class Position(Timestamped, Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    title_ar: Mapped[str] = mapped_column(String(200))
    title_en: Mapped[str] = mapped_column(String(200))
    grade: Mapped[str | None] = mapped_column(String(20))
    is_management: Mapped[bool] = mapped_column(Boolean, default=False)
    is_head: Mapped[bool] = mapped_column(Boolean, default=False)  # head of the unit
    reports_to_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"))
    status: Mapped[str] = mapped_column(String(20), default="filled")  # filled | vacant | abolished | frozen


class Employee(Timestamped, Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_no: Mapped[str] = mapped_column(String(40), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    monthly_salary: Mapped[Decimal] = mapped_column(Numeric(14, 2))  # sensitive: hr.sensitive.read
    hire_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | seconded | transferred_out | ended
    employer_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))


class EmploymentHistory(Base):
    __tablename__ = "employment_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    from_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    to_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    from_position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"))
    to_position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"))
    to_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("restructuring_plans.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------- phase 2: HR operations
LEAVE_TYPES = ("annual", "sick", "emergency", "maternity", "unpaid", "official")


class LeaveRequest(Timestamped, Base):
    __tablename__ = "leave_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    leave_type: Mapped[str] = mapped_column(String(20), default="annual")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|approved|rejected|cancelled
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


class AttendanceRecord(Base):
    __tablename__ = "attendance"
    __table_args__ = (UniqueConstraint("employee_id", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(12))  # present | late | absent | leave | remote
    minutes_late: Mapped[int] = mapped_column(Integer, default=0)


class Evaluation(Timestamped, Base):
    __tablename__ = "evaluations"
    __table_args__ = (UniqueConstraint("employee_id", "period"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    period: Mapped[str] = mapped_column(String(10))  # e.g. 2026
    score: Mapped[Decimal] = mapped_column(Numeric(3, 2))  # 1.00 .. 5.00
    goals: Mapped[list] = mapped_column(JSONType, default=list)  # [{goal, weight, score}]
    notes: Mapped[str | None] = mapped_column(Text)
    evaluator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | final


class Vacancy(Timestamped, Base):
    __tablename__ = "vacancies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    title_ar: Mapped[str] = mapped_column(String(200))
    title_en: Mapped[str] = mapped_column(String(200))
    requirements: Mapped[str | None] = mapped_column(Text)
    salary_offer: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | closed | filled | cancelled
    closes_on: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class Applicant(Timestamped, Base):
    __tablename__ = "applicants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    contact: Mapped[str | None] = mapped_column(String(200))
    stage: Mapped[str] = mapped_column(String(20), default="applied")  # applied|screening|interview|offer|hired|rejected
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))


class PayrollRun(Timestamped, Base):
    __tablename__ = "payroll_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period: Mapped[str] = mapped_column(String(7), unique=True)  # YYYY-MM
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | posted
    rules: Mapped[dict] = mapped_column(JSONType, default=dict)  # rules used (frozen)
    total_gross: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    total_deductions: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    total_net: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    employees: Mapped[int] = mapped_column(Integer, default=0)
    prepared_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PayrollLine(Base):
    __tablename__ = "payroll_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    basic: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    allowances: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    deductions: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    net: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    detail: Mapped[dict] = mapped_column(JSONType, default=dict)
