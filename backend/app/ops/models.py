"""Geography and operations: districts (PostGIS), facilities, service requests, violations, incidents."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow


class District(Base):
    __tablename__ = "districts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    population: Mapped[int | None] = mapped_column(Integer)
    area_km2: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    geom = mapped_column(Geometry("MULTIPOLYGON", srid=4326, spatial_index=True))


class Facility(Base):
    __tablename__ = "facilities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # school | hospital | clinic | park | service_center | police_station | ...
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    capacity: Mapped[int | None] = mapped_column(Integer)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))


class ServiceType(Base):
    __tablename__ = "service_types"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    owning_unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    sla_days: Mapped[int] = mapped_column(Integer, default=5)
    fee: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    keywords: Mapped[list] = mapped_column(JSONType, default=list)  # rule-based classifier fallback
    public: Mapped[bool] = mapped_column(Boolean, default=True)      # citizens may file it in the portal


class ServiceRequest(Timestamped, Base):
    __tablename__ = "service_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    type_id: Mapped[int] = mapped_column(ForeignKey("service_types.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="request")  # request | complaint | report
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | in_progress | closed | rejected
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    satisfaction: Mapped[int | None] = mapped_column(SmallInteger)  # 1..5
    channel: Mapped[str] = mapped_column(String(20), default="staff")  # staff | portal | phone | app
    citizen_id: Mapped[int | None] = mapped_column(ForeignKey("citizens.id"), index=True)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))


class Violation(Timestamped, Base):
    __tablename__ = "violations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)  # illegal_dumping | building | health | encroachment ...
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | confirmed | resolved | dismissed
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    source: Mapped[str] = mapped_column(String(30), default="inspection")  # inspection | citizen | ai_detection
    fine_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ref: Mapped[str | None] = mapped_column(String(40), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    violator_citizen_id: Mapped[int | None] = mapped_column(ForeignKey("citizens.id"), index=True)
    fine_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    # none | pending (under appeal: enforcement suspended) | upheld | cancelled | modified  - set by the court only
    appeal_status: Mapped[str] = mapped_column(String(20), default="none")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))


class Incident(Base):
    """Crisis / major incident (flood, outage, fire, infrastructure failure). Not personal surveillance."""

    __tablename__ = "incidents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(40))  # flood | fire | outage | infrastructure | public_health | other
    severity: Mapped[int] = mapped_column(SmallInteger, default=2)  # 1 low .. 4 critical
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)  # active | monitoring | resolved
    lead_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"))
    description: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))


class IncidentUpdate(Base):
    __tablename__ = "incident_updates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(String(20))
    severity: Mapped[int | None] = mapped_column(SmallInteger)


class IncidentLink(Base):
    __tablename__ = "incident_links"
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(30), primary_key=True)  # service_request | violation | project
    entity_id: Mapped[int] = mapped_column(Integer, primary_key=True)
