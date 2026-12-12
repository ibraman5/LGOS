"""Restructuring plans: an ordered list of structural operations that move through draft → approval → execution."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models import JSONType
from app.db import Base, Timestamped

PLAN_STATUSES = ("draft", "submitted", "approved", "rejected", "executed", "failed")


class RestructuringPlan(Timestamped, Base):
    __tablename__ = "restructuring_plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    justification: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    effective_year: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_note: Mapped[str | None] = mapped_column(Text)
    executed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual | simulator | advisor_draft
    source_ref: Mapped[str | None] = mapped_column(String(60))
    preview: Mapped[dict | None] = mapped_column(JSONType)  # last impact preview
    result: Mapped[dict | None] = mapped_column(JSONType)   # execution report

    operations: Mapped[list[RestructuringOperation]] = relationship(
        order_by="RestructuringOperation.seq", cascade="all, delete-orphan", lazy="selectin")


class RestructuringOperation(Base):
    __tablename__ = "restructuring_operations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("restructuring_plans.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    op_type: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSONType, default=dict)
    note: Mapped[str | None] = mapped_column(Text)
