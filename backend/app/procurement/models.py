"""Procurement, contracts, budget commitments and fixed assets.

Money flow: approved purchase request -> commitment (encumbrance) on a budget line -> tender -> contract
(commitment moves to the contract) -> payments (commitment released, line.spent increased).
available = allocated - transferred_out - spent - committed.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped


class Vendor(Timestamped, Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    registration_no: Mapped[str] = mapped_column(String(60), unique=True)
    category: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | suspended | blacklisted
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))  # if it is one of our companies


class PurchaseRequest(Timestamped, Base):
    __tablename__ = "purchase_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    budget_line_id: Mapped[int] = mapped_column(ForeignKey("budget_lines.id"), index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    title: Mapped[str] = mapped_column(String(300))
    justification: Mapped[str | None] = mapped_column(Text)
    estimated_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    method: Mapped[str] = mapped_column(String(20), default="open_tender")  # open_tender | limited | direct
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    # draft | submitted | approved | rejected | tendering | awarded | cancelled
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


class Tender(Timestamped, Base):
    __tablename__ = "tenders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    purchase_request_id: Mapped[int] = mapped_column(ForeignKey("purchase_requests.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | evaluation | awarded | cancelled
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    criteria: Mapped[dict] = mapped_column(JSONType, default=lambda: {"price_weight": 0.6, "technical_weight": 0.4})
    awarded_bid_id: Mapped[int | None] = mapped_column(Integer)
    awarded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    award_note: Mapped[str | None] = mapped_column(Text)


class Bid(Timestamped, Base):
    __tablename__ = "bids"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tender_id: Mapped[int] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    technical_score: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)  # 0..100
    status: Mapped[str] = mapped_column(String(20), default="submitted")  # submitted | disqualified | won | lost


class Contract(Timestamped, Base):
    __tablename__ = "contracts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    budget_line_id: Mapped[int] = mapped_column(ForeignKey("budget_lines.id"), index=True)
    tender_id: Mapped[int | None] = mapped_column(ForeignKey("tenders.id"))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"))
    value: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    paid: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)  # active | completed | terminated
    performance: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))  # vendor performance 1..5


class ContractPayment(Base):
    __tablename__ = "contract_payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("contracts.id", ondelete="CASCADE"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    invoice_ref: Mapped[str] = mapped_column(String(60))
    paid_on: Mapped[date] = mapped_column(Date)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class Commitment(Timestamped, Base):
    """Encumbrance on a budget line. `open_amount` is what is still reserved."""

    __tablename__ = "commitments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    budget_line_id: Mapped[int] = mapped_column(ForeignKey("budget_lines.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(30))  # purchase_request | contract
    source_id: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    open_amount: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | released | consumed


class Asset(Timestamped, Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))  # building | vehicle | equipment | it | land | infrastructure
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id"))
    acquired_on: Mapped[date] = mapped_column(Date)
    cost: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    useful_life_years: Mapped[int] = mapped_column(Integer, default=5)  # 0 = not depreciated (land)
    salvage_value: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="in_service")  # in_service|maintenance|disposed
    disposed_on: Mapped[date | None] = mapped_column(Date)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))  # transferred to a company
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False)

    def book_value(self, on: date) -> Decimal:
        if self.status == "disposed" or self.useful_life_years <= 0:
            return Decimal(0) if self.status == "disposed" else self.cost
        years = max(0.0, (on - self.acquired_on).days / 365.25)
        dep = (self.cost - self.salvage_value) * Decimal(min(years / self.useful_life_years, 1.0))
        return (self.cost - dep).quantize(Decimal("0.01"))
