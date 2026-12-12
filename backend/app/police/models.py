"""Local public safety - deliberately aggregate and place-based.

There is NO person entity here: no names, identity numbers, faces, plates or profiles, and no prediction
about individuals. Locations are snapped to a ~250 m grid on write, and map/stat endpoints suppress cells
with fewer than K reports (k-anonymity). Anything person-level belongs in the police force's own,
legally governed systems - not in a local-government platform.
"""

from __future__ import annotations

from datetime import date, datetime

from geoalchemy2 import Geometry
from sqlalchemy import Date, DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

SAFETY_CATEGORIES = ("traffic_accident", "theft", "vandalism", "public_order", "noise", "unsafe_area", "other")


class SafetyReport(Base):
    __tablename__ = "safety_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(30), index=True)
    severity: Mapped[int] = mapped_column(SmallInteger, default=1)  # 1..3
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str] = mapped_column(String(20), default="police")  # police | citizen | traffic
    status: Mapped[str] = mapped_column(String(20), default="recorded")  # recorded | referred | closed
    summary: Mapped[str | None] = mapped_column(Text)  # free text is screened for personal data on write
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    geom = mapped_column(Geometry("POINT", srid=4326, spatial_index=True))  # grid-snapped


class PatrolShift(Base):
    __tablename__ = "patrol_shifts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    shift: Mapped[str] = mapped_column(String(10))  # morning | evening | night
    units: Mapped[int] = mapped_column(Integer, default=1)
    hours: Mapped[int] = mapped_column(Integer, default=8)
