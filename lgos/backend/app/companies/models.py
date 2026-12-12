"""Companies owned by, partly owned by, or contracted to the local government."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped

RELATIONSHIPS = ("wholly_owned", "joint", "subsidiary", "contractor", "concession", "ppp", "public_service")


class Company(Timestamped, Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    relationship: Mapped[str] = mapped_column(String(30))
    legal_form: Mapped[str] = mapped_column(String(60), default="LLC")
    activity: Mapped[str | None] = mapped_column(String(200))
    ownership_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)
    capital: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    parent_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    origin_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))  # set when a unit was corporatised
    supervising_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))  # ownership oversight
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | in_formation | divested | dissolved
    founded_on: Mapped[date | None] = mapped_column(Date)
    board: Mapped[list] = mapped_column(JSONType, default=list)
    notes: Mapped[str | None] = mapped_column(Text)


class CompanyFinancials(Base):
    __tablename__ = "company_financials"
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    revenue: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    expenses: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    government_payments: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)  # contracts/subsidies from us
    employees: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def profit(self) -> Decimal:
        return self.revenue - self.expenses


class OwnershipEvent(Timestamped, Base):
    """Privatization, renationalization, capital changes and mergers - proposed, approved by someone else, executed."""

    __tablename__ = "company_ownership_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # privatization | renationalization | capital_change | merger
    target_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))  # merger: absorbed into
    share_before: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    share_after: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    capital_after: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    proceeds: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)  # + received, - paid
    counterparty: Mapped[str | None] = mapped_column(String(200))
    rationale: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)  # proposed|approved|rejected|executed
    proposed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_id: Mapped[int | None] = mapped_column(ForeignKey("decisions.id"))


class BoardMember(Base):
    __tablename__ = "company_board_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(40), default="member")  # chair | member | independent
    since: Mapped[date | None] = mapped_column(Date)
    until: Mapped[date | None] = mapped_column(Date)
