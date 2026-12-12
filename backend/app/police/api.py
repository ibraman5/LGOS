"""Local public safety API - aggregate and place-based only (see police/models.py).

Guarantees enforced here:
  * no endpoint returns an individual report's exact location; maps use grid cells with >= K_MIN reports;
  * free text is rejected if it looks like it contains personal data (ID numbers, phones, plates, emails);
  * there is no person entity and no person-level prediction anywhere in the module.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import require, require_module
from app.db import get_db, utcnow
from app.geo import district_at
from app.ops.models import District
from app.police.models import SAFETY_CATEGORIES, PatrolShift, SafetyReport

router = APIRouter(prefix="/api/police", tags=["public safety"], dependencies=[Depends(require_module("police"))])

GRID_DEG = 0.0025  # ~250-280 m
K_MIN = 3          # cells with fewer reports are suppressed
PII_PATTERNS = [
    re.compile(r"\d{8,}"),                                   # national id / phone numbers
    re.compile(r"\+?\d[\d\s-]{8,}\d"),                       # spaced phone numbers
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),                  # email
    re.compile(r"\b[A-Z]{3}\s?-?\d{3,4}\b"),                 # latin vehicle plates
    re.compile(r"[ء-ي]\s?[ء-ي]\s?[ء-ي]\s?\d{3,4}"),  # arabic plates
]


def snap(v: float) -> float:
    return round(round(v / GRID_DEG) * GRID_DEG, 6)


def pii_found(text: str | None) -> bool:
    return bool(text) and any(p.search(text) for p in PII_PATTERNS)


class ReportIn(BaseModel):
    category: str
    severity: int = Field(1, ge=1, le=3)
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    occurred_at: datetime
    source: str = Field("police", pattern="^(police|citizen|traffic)$")
    summary: str | None = Field(None, max_length=1000)


@router.post("/reports", status_code=201)
def record(body: ReportIn, db: Session = Depends(get_db), p: Principal = Depends(require("police.manage"))):
    if body.category not in SAFETY_CATEGORIES:
        raise HTTPException(422, f"category must be one of {SAFETY_CATEGORIES}")
    if pii_found(body.summary):
        raise HTTPException(422, "The summary appears to contain personal data (ID, phone, plate or email). "
                                 "This platform stores place-based information only - remove it.")
    lat, lng = snap(body.lat), snap(body.lng)
    r = SafetyReport(category=body.category, severity=body.severity, occurred_at=body.occurred_at, source=body.source,
                     summary=body.summary, district_id=district_at(db, body.lat, body.lng),
                     geom=f"SRID=4326;POINT({lng} {lat})")
    db.add(r)
    db.flush()
    audit.record(db, actor=p, action="safety.record", entity_type="safety_report", entity_id=r.id,
                 summary=f"Safety report ({r.category})", ip=p.ip)
    db.commit()
    return {"id": r.id, "district_id": r.district_id, "snapped_to": [lat, lng]}


@router.get("/stats")
def stats(days: int = Query(90, ge=7, le=730), db: Session = Depends(get_db), p: Principal = Depends(require("police.read"))):
    since = utcnow() - timedelta(days=days)
    rows = db.execute(select(SafetyReport.category, SafetyReport.district_id, SafetyReport.occurred_at, SafetyReport.severity)
                      .where(SafetyReport.occurred_at >= since)).all()
    districts = {d.id: d for d in db.scalars(select(District))}
    patrol = dict(db.execute(select(PatrolShift.district_id, func.sum(PatrolShift.units * PatrolShift.hours))
                             .where(PatrolShift.day >= since.date()).group_by(PatrolShift.district_id)).all())
    by_cat: dict[str, int] = {}
    by_hour = [0] * 24
    by_district: dict[int, dict] = {}
    weekly: dict[str, int] = {}
    for cat, did, at, sev in rows:
        by_cat[cat] = by_cat.get(cat, 0) + 1
        by_hour[at.astimezone().hour] += 1
        wk = (at.date() - timedelta(days=at.weekday())).isoformat()
        weekly[wk] = weekly.get(wk, 0) + 1
        if did:
            x = by_district.setdefault(did, {"district_id": did, "reports": 0, "serious": 0})
            x["reports"] += 1
            x["serious"] += 1 if sev >= 3 else 0
    out_d = []
    for did, d in districts.items():
        x = by_district.get(did, {"district_id": did, "reports": 0, "serious": 0})
        pop = d.population or 0
        hours = int(patrol.get(did) or 0)
        x.update({"name_ar": d.name_ar, "name_en": d.name_en, "population": pop,
                  "per_10k": round(x["reports"] / pop * 10000, 2) if pop else None,
                  "patrol_hours": hours,
                  "reports_per_100_patrol_hours": round(x["reports"] / hours * 100, 1) if hours else None})
        out_d.append(x)
    return {"days": days, "total": len(rows), "by_category": by_cat, "by_hour": by_hour,
            "weekly": [{"week": k, "reports": v} for k, v in sorted(weekly.items())],
            "districts": sorted(out_d, key=lambda x: -(x["per_10k"] or 0)),
            "privacy": f"Place-based aggregates only; map cells with fewer than {K_MIN} reports are hidden."}


@router.get("/grid")
def grid(days: int = Query(90, ge=7, le=730), category: str | None = None, db: Session = Depends(get_db),
         p: Principal = Depends(require("police.read"))):
    since = utcnow() - timedelta(days=days)
    q = select(func.ST_X(SafetyReport.geom), func.ST_Y(SafetyReport.geom), func.count()) \
        .where(SafetyReport.occurred_at >= since).group_by(func.ST_X(SafetyReport.geom), func.ST_Y(SafetyReport.geom))
    if category:
        q = q.where(SafetyReport.category == category)
    feats = []
    for x, y, n in db.execute(q).all():
        if n < K_MIN:
            continue
        h = GRID_DEG / 2
        feats.append({"type": "Feature", "properties": {"reports": n},
                      "geometry": {"type": "Polygon", "coordinates": [[[x - h, y - h], [x + h, y - h], [x + h, y + h],
                                                                       [x - h, y + h], [x - h, y - h]]]}})
    return {"type": "FeatureCollection", "features": feats, "k_min": K_MIN}


class ShiftIn(BaseModel):
    district_id: int
    day: date
    shift: str = Field(..., pattern="^(morning|evening|night)$")
    units: int = Field(1, ge=1, le=100)
    hours: int = Field(8, ge=1, le=12)


@router.post("/shifts", status_code=201)
def add_shift(body: ShiftIn, db: Session = Depends(get_db), p: Principal = Depends(require("police.manage"))):
    s = PatrolShift(**body.model_dump())
    db.add(s)
    audit.record(db, actor=p, action="safety.shift", entity_type="district", entity_id=body.district_id,
                 summary=f"Patrol shift {body.day} {body.shift} x{body.units}", ip=p.ip)
    db.commit()
    return {"id": s.id}
