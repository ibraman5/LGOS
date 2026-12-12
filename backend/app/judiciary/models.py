"""Courts and local legislation.

Independence (enforced): court units are `judicial` in the org tree, so executive grants never reach case
details (see core/authz). Executives get aggregate statistics only. Judgments are immutable once issued:
a database trigger rejects UPDATE/DELETE; corrections are separate records issued by the court.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow

CASE_KINDS = ("municipal_violation_appeal", "administrative", "civil", "commercial", "labor", "other")


class CourtCase(Timestamped, Base):
    __tablename__ = "court_cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    court_unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300))
    parties: Mapped[list] = mapped_column(JSONType, default=list)  # [{role: claimant|respondent, name}]
    filed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="filed", index=True)
    # filed | scheduled | in_session | judgment | closed | withdrawn
    judge_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    violation_id: Mapped[int | None] = mapped_column(ForeignKey("violations.id"))
    respondent_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))  # executive body sued
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Hearing(Base):
    __tablename__ = "hearings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("court_cases.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    room: Mapped[str | None] = mapped_column(String(40))
    outcome: Mapped[str | None] = mapped_column(Text)


class Judgment(Base):
    __tablename__ = "judgments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("court_cases.id"), unique=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    judge_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    outcome: Mapped[str] = mapped_column(String(30))  # upheld | cancelled | modified | for_claimant | for_respondent | dismissed
    summary: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))


class JudgmentCorrection(Base):
    __tablename__ = "judgment_corrections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    judgment_id: Mapped[int] = mapped_column(ForeignKey("judgments.id"), index=True)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    judge_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(Text)


class Regulation(Timestamped, Base):
    """Local by-laws / regulations: public law, readable by everyone; drafted by the executive, enacted by the council."""

    __tablename__ = "regulations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    title_ar: Mapped[str] = mapped_column(String(300))
    title_en: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)  # draft | council_review | enacted | repealed
    drafted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    enacted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    enacted_on: Mapped[date | None] = mapped_column(Date)
    repealed_on: Mapped[date | None] = mapped_column(Date)
    supersedes_id: Mapped[int | None] = mapped_column(ForeignKey("regulations.id"))
    tags: Mapped[list] = mapped_column(JSONType, default=list)
