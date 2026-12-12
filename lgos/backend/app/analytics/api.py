"""AI-assisted analytics API: suggestions only - a person confirms before anything is created or changed."""

from __future__ import annotations

import secrets
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import service
from app.analytics.models import AiSuggestion
from app.core import audit, files
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, utcnow
from app.geo import district_at, ewkt
from app.ops.models import Violation

router = APIRouter(prefix="/api/analytics", tags=["ai analytics"], dependencies=[Depends(require_module("analytics"))])


def out(s: AiSuggestion) -> dict:
    return {"id": s.id, "kind": s.kind, "engine": s.engine, "output": s.output, "accepted": s.accepted,
            "created_at": s.created_at, "note": "Suggestion only - review before acting."}


class ClassifyIn(BaseModel):
    text: str = Field(..., min_length=5, max_length=4000)


@router.post("/classify-request")
def classify(body: ClassifyIn, db: Session = Depends(get_db), p: Principal = Depends(require("analytics.use"))):
    s = service.classify_request(db, body.text, p.id)
    db.commit()
    return out(s)


@router.post("/photo")
async def photo(file: UploadFile = File(...), note: str | None = Form(None), db: Session = Depends(get_db),
                p: Principal = Depends(require("analytics.use"))):
    data = await file.read()
    files.check_upload(data, {"image/png", "image/jpeg", "image/webp"})
    try:
        s = service.analyze_photo(db, data, p.id, note)
    except service.AnalyticsUnavailable as e:
        raise HTTPException(503, str(e)) from None
    audit.record(db, actor=p, action="ai.photo", entity_type="ai_suggestion", entity_id=s.id,
                 summary=f"Photo analysed: {s.output.get('kind')} ({s.engine})", ip=p.ip)
    db.commit()
    return out(s)


class AcceptViolationIn(BaseModel):
    kind: str
    unit_id: int
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    description: str = Field(..., min_length=5)
    fine_amount: Decimal | None = Field(None, ge=0)


@router.post("/suggestions/{sid}/accept-violation", status_code=201)
def accept_violation(sid: int, body: AcceptViolationIn, db: Session = Depends(get_db),
                     p: Principal = Depends(require("analytics.use"))):
    s = db.get(AiSuggestion, sid)
    if s is None or s.kind != "photo_violation":
        raise HTTPException(404, "Not found")
    if s.accepted is not None:
        raise HTTPException(409, "Already decided.")
    if not p.can("services.manage", unit_id=body.unit_id):
        raise forbid("Recording a violation needs services.manage on that unit.")
    n = (db.scalar(select(func.count()).select_from(Violation)) or 0) + 1
    v = Violation(ref=f"VIO-{utcnow():%y}-{n:05d}-{secrets.token_hex(1).upper()}", kind=body.kind, status="open", unit_id=body.unit_id,
                  district_id=district_at(db, body.lat, body.lng), source="ai_detection", description=body.description,
                  fine_amount=body.fine_amount, geom=ewkt(body.lat, body.lng))
    db.add(v)
    s.accepted, s.decided_by, s.decided_at = (body.kind == s.output.get("kind")), p.id, utcnow()
    s.entity_type, s.entity_id = "violation", None
    db.flush()
    s.entity_id = v.id
    audit.record(db, actor=p, action="ai.accept", entity_type="violation", entity_id=v.id,
                 summary=f"Violation {v.ref} recorded after AI suggestion #{s.id} (human-confirmed kind {body.kind})", ip=p.ip)
    db.commit()
    return {"violation_id": v.id, "ref": v.ref}


class DecideIn(BaseModel):
    accepted: bool


@router.post("/suggestions/{sid}/decide")
def decide(sid: int, body: DecideIn, db: Session = Depends(get_db), p: Principal = Depends(require("analytics.use"))):
    s = db.get(AiSuggestion, sid)
    if s is None:
        raise HTTPException(404, "Not found")
    s.accepted, s.decided_by, s.decided_at = body.accepted, p.id, utcnow()
    db.commit()
    return out(s)


@router.get("/quality")
def quality(db: Session = Depends(get_db), p: Principal = Depends(require("analytics.use", "advisor.logs"))):
    """How often people accepted the suggestions, per engine - the basis for deciding whether a model is useful."""
    rows = db.execute(select(AiSuggestion.kind, AiSuggestion.engine, AiSuggestion.accepted, func.count())
                      .group_by(AiSuggestion.kind, AiSuggestion.engine, AiSuggestion.accepted)).all()
    agg: dict[tuple, dict] = {}
    for kind, eng, acc, n in rows:
        a = agg.setdefault((kind, eng), {"kind": kind, "engine": eng, "total": 0, "accepted": 0, "rejected": 0, "undecided": 0})
        a["total"] += n
        a["accepted" if acc is True else "rejected" if acc is False else "undecided"] += n
    for a in agg.values():
        dec = a["accepted"] + a["rejected"]
        a["acceptance_rate"] = round(a["accepted"] / dec, 3) if dec else None
    return list(agg.values())
