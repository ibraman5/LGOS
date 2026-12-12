"""Institutional memory: decisions with expected and actual outcomes, directives, lessons, handover briefs."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Computed, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow

DECISION_STATUSES = ("draft", "proposed", "approved", "rejected", "superseded", "withdrawn")
DECISION_KINDS = ("administrative", "financial", "structural", "policy", "development", "regulatory", "operational")


class Decision(Timestamped, Base):
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30), default="administrative", index=True)
    context: Mapped[str] = mapped_column(Text)                         # the problem / situation
    options: Mapped[list] = mapped_column(JSONType, default=list)      # [{title, pros, cons, chosen}]
    decision_text: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    expected_outcomes: Mapped[list] = mapped_column(JSONType, default=list)  # [{metric, baseline, target, by}]
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    proposed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_date: Mapped[date | None] = mapped_column(Date, index=True)
    tags: Mapped[list] = mapped_column(JSONType, default=list)
    superseded_by_id: Mapped[int | None] = mapped_column(ForeignKey("decisions.id"))
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual | advisor_draft | simulator | restructuring
    search = mapped_column(TSVECTOR, Computed(
        "to_tsvector('simple', coalesce(title,'') || ' ' || coalesce(context,'') || ' ' || "
        "coalesce(decision_text,'') || ' ' || coalesce(rationale,''))", persisted=True))

    links: Mapped[list[DecisionLink]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    outcomes: Mapped[list[DecisionOutcome]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="DecisionOutcome.at")

    __table_args__ = (Index("ix_decisions_search", "search", postgresql_using="gin"),)


class DecisionLink(Base):
    __tablename__ = "decision_links"
    decision_id: Mapped[int] = mapped_column(ForeignKey("decisions.id", ondelete="CASCADE"), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30), primary_key=True)  # org_unit | project | company | district | plan | scenario
    entity_id: Mapped[int] = mapped_column(Integer, primary_key=True)


class DecisionOutcome(Base):
    __tablename__ = "decision_outcomes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    decision_id: Mapped[int] = mapped_column(ForeignKey("decisions.id", ondelete="CASCADE"), index=True)
    metric: Mapped[str] = mapped_column(String(200))
    expected: Mapped[str | None] = mapped_column(String(100))
    actual: Mapped[str] = mapped_column(String(100))
    assessment: Mapped[str] = mapped_column(String(20))  # achieved | partial | not_achieved | too_early
    notes: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Directive(Timestamped, Base):
    """An instruction from the governor/leadership, tracked until done."""

    __tablename__ = "directives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    text: Mapped[str] = mapped_column(Text)
    issued_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | in_progress | done | cancelled
    progress: Mapped[int] = mapped_column(Integer, default=0)
    progress_notes: Mapped[list] = mapped_column(JSONType, default=list)  # [{at, by, note, progress}]
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_id: Mapped[int | None] = mapped_column(ForeignKey("decisions.id"))

    @property
    def is_overdue(self) -> bool:
        return self.status in ("open", "in_progress") and self.due_date < date.today()


class Lesson(Timestamped, Base):
    __tablename__ = "lessons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(30))
    entity_id: Mapped[int | None] = mapped_column(Integer)
    tags: Mapped[list] = mapped_column(JSONType, default=list)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    search = mapped_column(TSVECTOR, Computed(
        "to_tsvector('simple', coalesce(title,'') || ' ' || coalesce(body,''))", persisted=True))
    __table_args__ = (Index("ix_lessons_search", "search", postgresql_using="gin"),)


class HandoverBrief(Base):
    __tablename__ = "handover_briefs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    outgoing_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    incoming_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    trigger: Mapped[str] = mapped_column(String(30), default="manual")  # manual | head_change
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    generated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    content: Mapped[dict] = mapped_column(JSONType, default=dict)
