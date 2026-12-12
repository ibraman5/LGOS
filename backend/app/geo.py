"""Small geo helpers shared by modules."""

from __future__ import annotations

from geoalchemy2.functions import ST_Contains, ST_MakePoint, ST_SetSRID
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ops.models import District


def district_at(db: Session, lat: float | None, lng: float | None) -> int | None:
    if lat is None or lng is None:
        return None
    point = ST_SetSRID(ST_MakePoint(lng, lat), 4326)
    return db.scalar(select(District.id).where(ST_Contains(District.geom, point)))


def ewkt(lat: float | None, lng: float | None) -> str | None:
    return None if lat is None or lng is None else f"SRID=4326;POINT({lng} {lat})"
