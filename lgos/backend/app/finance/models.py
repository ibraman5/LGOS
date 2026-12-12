"""Budget lines tied to org units, with lineage so restructuring never loses financial history."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, Timestamped, utcnow

CATEGORIES = ("payroll", "operations", "maintenance", "capital", "programs", "company_subsidy", "other")


class BudgetLine(Timestamped, Base):
    __tablename__ = "budget_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(ForeignKey("fiscal_years.year"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    category: Mapped[str] = mapped_column(String(30), index=True)
    allocated: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    committed: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    spent: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)  # active | closed
    # Unspent allocation moved to a successor line when restructured (closed line keeps what it actually used).
    # Invariant per year: sum(allocated - transferred_out) over ALL lines never changes through restructuring.
    transferred_out: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    source_line_id: Mapped[int | None] = mapped_column(ForeignKey("budget_lines.id"))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    closed_reason: Mapped[str | None] = mapped_column(Text)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("restructuring_plans.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Revenue(Base):
    __tablename__ = "revenues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(ForeignKey("fiscal_years.year"), index=True)
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), index=True)
    source: Mapped[str] = mapped_column(String(60))  # fees, licences, rents, fines, transfers...
    planned: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    actual: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)


class MonthlySpend(Base):
    """Spend per budget line per month; feeds trend charts."""

    __tablename__ = "monthly_spend"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("budget_lines.id"), index=True)
    month: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
