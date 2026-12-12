"""Organisational structure: configurable unit types, units with three independent parent links, history."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models import JSONType
from app.db import Base, Timestamped, utcnow

UNIT_KINDS = ("administrative", "authority", "council", "company", "independent", "executive_office")
INDEPENDENCE = ("none", "oversight", "judicial")
UNIT_STATUS = ("active", "disabled", "archived")


class OrgUnitType(Base):
    """Defined per government: e.g. ministry, agency, general directorate, department, section, authority."""

    __tablename__ = "org_unit_types"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    name_ar: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str] = mapped_column(String(120))
    rank: Mapped[int] = mapped_column(Integer, default=50)  # lower = higher in hierarchy (display only)
    kind: Mapped[str] = mapped_column(String(30), default="administrative")


class OrgUnit(Timestamped, Base):
    __tablename__ = "org_units"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name_ar: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200))
    type_key: Mapped[str] = mapped_column(ForeignKey("org_unit_types.key"))
    # Three independent relationships: who it reports to, who funds it, who oversees it.
    admin_parent_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), index=True)
    financial_parent_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), index=True)
    oversight_parent_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), index=True)
    independence: Mapped[str] = mapped_column(String(20), default="none")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    mandate: Mapped[str | None] = mapped_column(Text)
    successor_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"))
    successor_company_id: Mapped[int | None] = mapped_column(Integer)  # set when converted to a company
    established_on: Mapped[date | None] = mapped_column(Date)
    dissolved_on: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    def label(self, locale: str = "ar") -> str:
        return self.name_ar if locale == "ar" else self.name_en


class OrgUnitHistory(Base):
    """Every structural change to a unit: what, when, by whom, why, and which plan carried it."""

    __tablename__ = "org_unit_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    change_type: Mapped[str] = mapped_column(String(40))
    before: Mapped[dict] = mapped_column(JSONType, default=dict)
    after: Mapped[dict] = mapped_column(JSONType, default=dict)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("restructuring_plans.id"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    justification: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


def unit_snapshot(u: OrgUnit) -> dict:
    return {
        "code": u.code, "name_ar": u.name_ar, "name_en": u.name_en, "type_key": u.type_key,
        "admin_parent_id": u.admin_parent_id, "financial_parent_id": u.financial_parent_id,
        "oversight_parent_id": u.oversight_parent_id, "independence": u.independence, "status": u.status,
        "successor_unit_id": u.successor_unit_id, "successor_company_id": u.successor_company_id,
    }
