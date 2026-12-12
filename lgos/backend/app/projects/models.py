"""Development and infrastructure projects."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from geoalchemy2 import Geometry
from sqlalchemy import Boolean, Date, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, Timestamped


class Project(Timestamped, Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name_ar: Mapped[str] = mapped_column(String(300))
    name_en: Mapped[str] = mapped_column(String(300))
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id"), index=True)
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    budget_line_id: Mapped[int | None] = mapped_column(ForeignKey("budget_lines.id"))
    contractor_company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"))
    sector: Mapped[str] = mapped_column(String(40), default="infrastructure")
    planned_cost: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    actual_cost: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)
    remaining_commitment: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=0)  # still to be paid this year
    planned_start: Mapped[date] = mapped_column(Date)
    planned_end: Mapped[date] = mapped_column(Date)
    forecast_end: Mapped[date | None] = mapped_column(Date)
    progress: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)          # actual %
    planned_progress: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=0)  # where it should be today %
    status: Mapped[str] = mapped_column(String(20), default="in_progress", index=True)  # planned | in_progress | on_hold | completed | cancelled
    strategic: Mapped[bool] = mapped_column(Boolean, default=False)
    priority_score: Mapped[int] = mapped_column(Integer, default=50)  # 0-100, set by planning
    risk_notes: Mapped[str | None] = mapped_column(Text)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))

    @property
    def schedule_gap(self) -> float:
        return float(self.planned_progress) - float(self.progress)

    @property
    def cost_variance_pct(self) -> float:
        if not self.planned_cost:
            return 0.0
        expected = float(self.planned_cost) * float(self.progress) / 100
        return round((float(self.actual_cost) - expected) / float(self.planned_cost) * 100, 1)
