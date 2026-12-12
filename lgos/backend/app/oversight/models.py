"""Oversight and integrity: audit findings with executive responses, anonymous integrity reports,
conflict-of-interest declarations.

Independence rules (enforced in the API, see oversight/api.py):
  * findings are opened and closed only by the oversight domain; the audited unit can respond, never close;
  * integrity reports are visible only to the oversight domain; anonymous reporters are not traced
    (no IP or account stored) and follow up with a one-time tracking code (only its hash is stored).
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, Timestamped, utcnow


class AuditFinding(Timestamped, Base):
    __tablename__ = "audit_findings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    oversight_unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    subject_unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    severity: Mapped[int] = mapped_column(SmallInteger, default=2)  # 1 low .. 4 critical
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    # open | responded | implementing | closed | escalated
    due_date: Mapped[date | None] = mapped_column(Date)
    opened_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closure_note: Mapped[str | None] = mapped_column(Text)


class FindingResponse(Base):
    __tablename__ = "finding_responses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    finding_id: Mapped[int] = mapped_column(ForeignKey("audit_findings.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    side: Mapped[str] = mapped_column(String(20))  # executive | oversight
    text: Mapped[str] = mapped_column(Text)
    action_plan: Mapped[str | None] = mapped_column(Text)
    progress: Mapped[int | None] = mapped_column(Integer)


class IntegrityReport(Timestamped, Base):
    __tablename__ = "integrity_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    tracking_hash: Mapped[str] = mapped_column(String(64), unique=True)
    category: Mapped[str] = mapped_column(String(40))  # bribery | misuse_of_funds | conflict_of_interest | abuse | other
    subject_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    description: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(20), default="portal")  # portal | staff | hotline
    status: Mapped[str] = mapped_column(String(20), default="received", index=True)
    # received | assessing | investigating | referred | closed_substantiated | closed_unsubstantiated
    public_note: Mapped[str | None] = mapped_column(Text)  # what the reporter sees
    handler_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))


class InterestDeclaration(Timestamped, Base):
    """A staff member declares a personal interest (ownership, family, employment) in a vendor or company.
    Procurement refuses to let a declarant approve or award anything involving that party."""

    __tablename__ = "interest_declarations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), index=True)
    nature: Mapped[str] = mapped_column(String(40))  # ownership | family | employment | board | other
    details: Mapped[str | None] = mapped_column(Text)
    declared_on: Mapped[date] = mapped_column(Date)
    ended_on: Mapped[date | None] = mapped_column(Date)
