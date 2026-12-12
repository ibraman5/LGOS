"""No-code workflow engine: definitions (versioned), cases, events, attachments.

A definition is data, not code: an ordered list of stages, each owned by an org unit, with an SLA, the
actions allowed there, an optional entry condition on the form data, and optional separation of duties.
A case freezes the definition it was opened under (snapshot), so editing a definition never changes
the rules of applications already in progress.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow

CATEGORIES = ("permit", "license", "inspection", "certificate", "service", "other")
CASE_STATUSES = ("submitted", "in_review", "returned", "approved", "rejected", "cancelled")
OPEN_CASE = ("submitted", "in_review", "returned")


class WorkflowDefinition(Timestamped, Base):
    __tablename__ = "workflow_definitions"
    __table_args__ = (UniqueConstraint("key", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(30), default="permit")
    description: Mapped[str | None] = mapped_column(Text)
    owning_unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    # [{key,label_ar,label_en,type:text|number|date|select|textarea|boolean,required,options:[...]}]
    form_schema: Mapped[list] = mapped_column(JSONType, default=list)
    # [{key,name_ar,name_en,unit_id,sla_days,actions:[approve,return,reject],when:{field,op,value}|null,
    #   distinct_actor:bool, required_attachments:[kind]}]
    stages: Mapped[list] = mapped_column(JSONType, default=list)
    # [{label_ar,label_en,amount, per_field?:str, when?:{...}}]
    fee_rules: Mapped[list] = mapped_column(JSONType, default=list)
    required_attachments: Mapped[list] = mapped_column(JSONType, default=list)  # [{kind,label_ar,label_en}]
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)  # draft | active | retired
    public: Mapped[bool] = mapped_column(Boolean, default=True)  # offered in the citizen portal
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    published_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Case(Timestamped, Base):
    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    definition_id: Mapped[int] = mapped_column(ForeignKey("workflow_definitions.id"), index=True)
    snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)  # frozen definition (stages, fees, form)
    applicant_citizen_id: Mapped[int | None] = mapped_column(ForeignKey("citizens.id"), index=True)
    applicant_name: Mapped[str] = mapped_column(String(200))
    applicant_contact: Mapped[str | None] = mapped_column(String(200))
    form_data: Mapped[dict] = mapped_column(JSONType, default=dict)
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="counter")  # portal | counter | api
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)
    stage_index: Mapped[int] = mapped_column(Integer, default=0)
    stage_key: Mapped[str | None] = mapped_column(String(60))
    assigned_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), index=True)
    stage_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    stage_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    fees_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    fees_paid: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True), nullable=True)


class CaseEvent(Base):
    __tablename__ = "case_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    actor_citizen_id: Mapped[int | None] = mapped_column(ForeignKey("citizens.id"))
    action: Mapped[str] = mapped_column(String(30))  # submit|approve|return|reject|resubmit|escalate|cancel|pay|reassign
    stage_key: Mapped[str | None] = mapped_column(String(60))
    to_stage_key: Mapped[str | None] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(Text)
    visible_to_applicant: Mapped[bool] = mapped_column(Boolean, default=True)


class CaseAttachment(Timestamped, Base):
    __tablename__ = "case_attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40), default="other")
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(200))
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    uploaded_by_citizen_id: Mapped[int | None] = mapped_column(ForeignKey("citizens.id"))
