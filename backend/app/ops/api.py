"""Local Operations Center: one map, many layers, live feed, crisis management, district indicators."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from geoalchemy2.functions import ST_AsGeoJSON, ST_Contains, ST_Intersects, ST_MakeEnvelope, ST_MakePoint, ST_SetSRID
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import current_principal, forbid, require, require_module
from app.db import get_db, session_factory, utcnow
from app.ops.models import (
    District,
    Facility,
    Incident,
    IncidentLink,
    IncidentUpdate,
    ServiceRequest,
    ServiceType,
    Violation,
)
from app.projects.models import Project

router = APIRouter(prefix="/api/ops", tags=["ops"], dependencies=[Depends(require_module("ops"))])

LAYERS = {
    "districts": ("ops.read", None), "requests": ("services.read", "services"), "complaints": ("services.read", "services"),
    "projects": ("projects.read", "projects"), "violations": ("ops.read", None), "incidents": ("ops.read", None),
    "facilities": ("ops.read", None),
}


def _bbox_filter(geom_col, bbox: str | None):
    if not bbox:
        return None
    try:
        w, s, e, n = (float(x) for x in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be 'west,south,east,north'") from None
    return ST_Intersects(geom_col, ST_MakeEnvelope(w, s, e, n, 4326))


def _feature(geojson: str | None, props: dict) -> dict | None:
    if not geojson:
        return None
    return {"type": "Feature", "geometry": json.loads(geojson), "properties": props}


@router.get("/layers")
def layers(p: Principal = Depends(current_principal)):
    """Layers this user may switch on (depends on permissions and enabled modules)."""
    return [{"key": k, "available": p.has_any(perm)} for k, (perm, _m) in LAYERS.items()]


@router.get("/layers/{layer}")
def layer(layer: str, bbox: str | None = None, district_id: int | None = None, status: str | None = None,
          days: int = Query(90, ge=1, le=3650), category: str | None = None,
          p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    if layer not in LAYERS:
        raise HTTPException(404, "Unknown layer")
    perm = LAYERS[layer][0]
    if not p.has_any(perm):
        raise forbid(f"Layer '{layer}' needs {perm}")
    since = datetime.now(UTC) - timedelta(days=days)
    ds = p.district_scope(perm)
    feats: list[dict | None] = []
    if layer == "districts":
        rows = db.execute(select(District, ST_AsGeoJSON(District.geom))).all()
        stats = district_stats(db, p)
        feats = [_feature(g, {"id": d.id, "code": d.code, "name_ar": d.name_ar, "name_en": d.name_en,
                              "population": d.population, **stats.get(d.id, {})})
                 for d, g in rows if ds is None or d.id in ds]
    elif layer in ("requests", "complaints"):
        scope = p.unit_scope(perm)
        stmt = (select(ServiceRequest, ServiceType, ST_AsGeoJSON(ServiceRequest.geom))
                .join(ServiceType, ServiceRequest.type_id == ServiceType.id)
                .where(ServiceRequest.unit_id.in_(scope), ServiceRequest.created_at >= since,
                       ServiceRequest.kind == ("complaint" if layer == "complaints" else "request")
                       if layer == "complaints" else ServiceRequest.kind != "complaint"))
        stmt = stmt.where(ServiceRequest.status.in_(status.split(","))) if status else stmt.where(
            ServiceRequest.status.in_(("open", "in_progress")))
        if category:
            stmt = stmt.where(ServiceType.key == category)
        feats = [_feature(g, {"id": r.id, "ref": r.ref, "type": t.key, "type_ar": t.name_ar, "type_en": t.name_en,
                              "status": r.status, "priority": r.priority, "unit_id": r.unit_id,
                              "district_id": r.district_id, "created_at": r.created_at.isoformat(),
                              "overdue": r.status in ("open", "in_progress") and r.due_at < datetime.now(UTC)})
                 for r, t, g in db.execute(_where_common(stmt, ServiceRequest, bbox, district_id, ds).limit(5000))]
    elif layer == "projects":
        scope = p.unit_scope(perm)
        stmt = select(Project, ST_AsGeoJSON(Project.geom)).where(Project.unit_id.in_(scope))
        stmt = stmt.where(Project.status.in_(status.split(","))) if status else stmt.where(
            Project.status.in_(("planned", "in_progress", "on_hold")))
        feats = [_feature(g, {"id": x.id, "code": x.code, "name_ar": x.name_ar, "name_en": x.name_en,
                              "status": x.status, "progress": float(x.progress),
                              "planned_progress": float(x.planned_progress), "delayed": x.schedule_gap >= 10,
                              "planned_cost": float(x.planned_cost), "strategic": x.strategic,
                              "district_id": x.district_id, "unit_id": x.unit_id})
                 for x, g in db.execute(_where_common(stmt, Project, bbox, district_id, ds))]
    elif layer == "violations":
        stmt = select(Violation, ST_AsGeoJSON(Violation.geom)).where(Violation.created_at >= since)
        stmt = stmt.where(Violation.status.in_(status.split(","))) if status else stmt.where(
            Violation.status.in_(("open", "confirmed")))
        if category:
            stmt = stmt.where(Violation.kind == category)
        feats = [_feature(g, {"id": v.id, "kind": v.kind, "status": v.status, "source": v.source,
                              "district_id": v.district_id, "created_at": v.created_at.isoformat()})
                 for v, g in db.execute(_where_common(stmt, Violation, bbox, district_id, ds).limit(5000))]
    elif layer == "incidents":
        stmt = select(Incident, ST_AsGeoJSON(Incident.geom))
        stmt = stmt.where(Incident.status.in_(status.split(","))) if status else stmt.where(Incident.status != "resolved")
        feats = [_feature(g, _incident_props(i)) for i, g in db.execute(_where_common(stmt, Incident, bbox, district_id, ds))]
    elif layer == "facilities":
        stmt = select(Facility, ST_AsGeoJSON(Facility.geom))
        if category:
            stmt = stmt.where(Facility.kind.in_(category.split(",")))
        if "police_station" not in (category or "") and "police" not in _enabled(db):
            stmt = stmt.where(Facility.kind != "police_station")
        feats = [_feature(g, {"id": f.id, "kind": f.kind, "name_ar": f.name_ar, "name_en": f.name_en,
                              "district_id": f.district_id, "capacity": f.capacity})
                 for f, g in db.execute(_where_common(stmt, Facility, bbox, district_id, ds))]
    return {"type": "FeatureCollection", "layer": layer, "features": [f for f in feats if f]}


def _enabled(db: Session) -> set[str]:
    from app.core.deps import enabled_modules
    return enabled_modules(db)


def _where_common(stmt, model, bbox, district_id, ds):
    bb = _bbox_filter(model.geom, bbox)
    if bb is not None:
        stmt = stmt.where(bb)
    if district_id:
        stmt = stmt.where(model.district_id == district_id)
    if ds is not None:
        stmt = stmt.where(model.district_id.in_(ds))
    return stmt


def _incident_props(i: Incident) -> dict:
    return {"id": i.id, "ref": i.ref, "title": i.title, "category": i.category, "severity": i.severity,
            "status": i.status, "lead_unit_id": i.lead_unit_id, "district_id": i.district_id,
            "started_at": i.started_at.isoformat(), "resolved_at": i.resolved_at.isoformat() if i.resolved_at else None,
            "description": i.description}


def district_stats(db: Session, p: Principal) -> dict[int, dict]:
    """Per-district operational indicators. Requests are attributed to districts spatially (PostGIS)."""
    out: dict[int, dict] = {}
    now = datetime.now(UTC)
    if p.has_any("services.read"):
        scope = p.unit_scope("services.read")
        rows = db.execute(
            select(District.id, func.count(ServiceRequest.id),
                   func.count(ServiceRequest.id).filter(ServiceRequest.due_at < now),
                   func.count(ServiceRequest.id).filter(ServiceRequest.kind == "complaint"))
            .join(ServiceRequest, ST_Contains(District.geom, ServiceRequest.geom))
            .where(ServiceRequest.status.in_(("open", "in_progress")), ServiceRequest.unit_id.in_(scope))
            .group_by(District.id)).all()
        for did, n, overdue, complaints in rows:
            out.setdefault(did, {}).update({"open_requests": n, "overdue_requests": overdue, "open_complaints": complaints})
    for did, n in db.execute(select(Violation.district_id, func.count()).where(
            Violation.status.in_(("open", "confirmed"))).group_by(Violation.district_id)):
        if did:
            out.setdefault(did, {})["open_violations"] = n
    for did, n in db.execute(select(Incident.district_id, func.count()).where(Incident.status != "resolved")
                             .group_by(Incident.district_id)):
        if did:
            out.setdefault(did, {})["active_incidents"] = n
    if p.has_any("projects.read"):
        scope = p.unit_scope("projects.read")
        for did, n, cost in db.execute(select(Project.district_id, func.count(), func.sum(Project.planned_cost))
                                       .where(Project.status.in_(("planned", "in_progress", "on_hold")),
                                              Project.unit_id.in_(scope)).group_by(Project.district_id)):
            if did:
                out.setdefault(did, {}).update({"active_projects": n, "project_investment": float(cost or 0)})
    pops = dict(db.execute(select(District.id, District.population)).all())
    for did, s in out.items():
        pop = pops.get(did) or 0
        if pop:
            s["requests_per_10k"] = round(s.get("open_requests", 0) / pop * 10000, 1)
            s["investment_per_capita"] = round(s.get("project_investment", 0) / pop, 1)
    return out


@router.get("/districts")
def districts(p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    stats = district_stats(db, p)
    ds = p.district_scope("ops.read")
    return [{"id": d.id, "code": d.code, "name_ar": d.name_ar, "name_en": d.name_en, "population": d.population,
             **stats.get(d.id, {})} for d in db.scalars(select(District).order_by(District.code))
            if ds is None or d.id in ds]


@router.get("/summary")
def summary(p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    now = datetime.now(UTC)
    day = now - timedelta(hours=24)
    out: dict = {"as_of": now.isoformat()}
    out["active_incidents"] = db.scalar(select(func.count()).select_from(Incident).where(Incident.status != "resolved"))
    out["critical_incidents"] = db.scalar(select(func.count()).select_from(Incident).where(
        Incident.status != "resolved", Incident.severity >= 3))
    out["open_violations"] = db.scalar(select(func.count()).select_from(Violation).where(
        Violation.status.in_(("open", "confirmed"))))
    if p.has_any("services.read"):
        scope = p.unit_scope("services.read")
        base = (ServiceRequest.unit_id.in_(scope),)
        out["requests_24h"] = db.scalar(select(func.count()).select_from(ServiceRequest).where(
            *base, ServiceRequest.created_at >= day))
        out["open_requests"] = db.scalar(select(func.count()).select_from(ServiceRequest).where(
            *base, ServiceRequest.status.in_(("open", "in_progress"))))
        out["overdue_requests"] = db.scalar(select(func.count()).select_from(ServiceRequest).where(
            *base, ServiceRequest.status.in_(("open", "in_progress")), ServiceRequest.due_at < now))
    if p.has_any("projects.read"):
        scope = p.unit_scope("projects.read")
        projs = db.scalars(select(Project).where(Project.unit_id.in_(scope),
                                                 Project.status.in_(("in_progress", "on_hold")))).all()
        out["active_projects"] = len(projs)
        out["delayed_projects"] = sum(1 for x in projs if x.schedule_gap >= 10)
    return out


def recent_events(db: Session, p: Principal, since: datetime, limit: int = 50) -> list[dict]:
    ev: list[dict] = []
    if p.has_any("services.read"):
        scope = p.unit_scope("services.read")
        for r, t in db.execute(select(ServiceRequest, ServiceType).join(ServiceType)
                               .where(ServiceRequest.created_at > since, ServiceRequest.unit_id.in_(scope))
                               .order_by(ServiceRequest.created_at.desc()).limit(limit)):
            ev.append({"at": r.created_at.isoformat(), "kind": r.kind, "title_ar": t.name_ar, "title_en": t.name_en,
                       "ref": r.ref, "id": r.id, "district_id": r.district_id, "priority": r.priority})
    for u, i in db.execute(select(IncidentUpdate, Incident).join(Incident).where(IncidentUpdate.at > since)
                           .order_by(IncidentUpdate.at.desc()).limit(limit)):
        ev.append({"at": u.at.isoformat(), "kind": "incident_update", "title_ar": i.title, "title_en": i.title,
                   "ref": i.ref, "id": i.id, "district_id": i.district_id, "note": u.note, "severity": i.severity})
    for v in db.scalars(select(Violation).where(Violation.created_at > since)
                        .order_by(Violation.created_at.desc()).limit(limit)):
        ev.append({"at": v.created_at.isoformat(), "kind": "violation", "title_ar": v.kind, "title_en": v.kind,
                   "ref": f"V-{v.id}", "id": v.id, "district_id": v.district_id})
    ev.sort(key=lambda e: e["at"], reverse=True)
    return ev[:limit]


@router.get("/feed")
def feed(hours: int = Query(24, ge=1, le=168), p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    return recent_events(db, p, datetime.now(UTC) - timedelta(hours=hours))


@router.get("/stream")
async def stream(request: Request, p: Principal = Depends(require("ops.read"))):
    """Server-Sent Events: pushes new operational events every few seconds."""
    user_id = p.id

    async def gen():
        since = datetime.now(UTC)
        yield "retry: 5000\n\n"
        while not await request.is_disconnected():
            await asyncio.sleep(5)
            with session_factory()() as db:
                from app.core.authz import build_principal
                from app.core.models import User
                user = db.get(User, user_id)
                if user is None or not user.is_active:
                    break
                pr = build_principal(db, user, mfa_passed=p.mfa_passed)
                events = recent_events(db, pr, since, limit=50)
            if events:
                since = datetime.fromisoformat(events[0]["at"])
                yield f"data: {json.dumps(events, ensure_ascii=False)}\n\n"
            else:
                yield ": keep-alive\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- incidents / crises
class IncidentIn(BaseModel):
    title: str = Field(..., min_length=3, max_length=300)
    category: str = Field(..., pattern="^(flood|fire|outage|infrastructure|public_health|weather|traffic|other)$")
    severity: int = Field(2, ge=1, le=4)
    lead_unit_id: int | None = None
    description: str | None = None
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)


class IncidentUpdateIn(BaseModel):
    note: str = Field(..., min_length=2)
    status: str | None = Field(None, pattern="^(active|monitoring|resolved)$")
    severity: int | None = Field(None, ge=1, le=4)


class LinkIn(BaseModel):
    entity_type: str = Field(..., pattern="^(service_request|violation|project)$")
    entity_id: int


@router.get("/incidents")
def list_incidents(status: str | None = None, p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    stmt = select(Incident).order_by(Incident.severity.desc(), Incident.started_at.desc())
    if status:
        stmt = stmt.where(Incident.status == status)
    return [_incident_props(i) for i in db.scalars(stmt.limit(300))]


@router.post("/incidents", status_code=201)
def create_incident(body: IncidentIn, p: Principal = Depends(require("ops.incident.manage")), db: Session = Depends(get_db)):
    if body.lead_unit_id and not p.can("ops.incident.manage", body.lead_unit_id):
        raise forbid("You cannot assign incidents to that unit.")
    point = ST_SetSRID(ST_MakePoint(body.lon, body.lat), 4326)
    district_id = db.scalar(select(District.id).where(ST_Contains(District.geom, point)))
    n = (db.scalar(select(func.count()).select_from(Incident)) or 0) + 1
    i = Incident(ref=f"INC-{datetime.now(UTC):%Y}-{n:04d}", title=body.title, category=body.category,
                 severity=body.severity, lead_unit_id=body.lead_unit_id, description=body.description,
                 district_id=district_id, created_by=p.id, geom=f"SRID=4326;POINT({body.lon} {body.lat})")
    db.add(i)
    db.flush()
    db.add(IncidentUpdate(incident_id=i.id, author_id=p.id, note="Incident opened", status="active", severity=body.severity))
    audit.record(db, actor=p, action="incident.create", entity_type="incident", entity_id=i.id,
                 summary=f"{i.ref} opened: {i.title} (severity {i.severity})")
    db.commit()
    return _incident_props(i)


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: int, p: Principal = Depends(require("ops.read")), db: Session = Depends(get_db)):
    i = db.get(Incident, incident_id)
    if i is None:
        raise HTTPException(404, "Incident not found")
    ups = db.scalars(select(IncidentUpdate).where(IncidentUpdate.incident_id == i.id).order_by(IncidentUpdate.at)).all()
    links = db.scalars(select(IncidentLink).where(IncidentLink.incident_id == i.id)).all()
    return {**_incident_props(i),
            "updates": [{"at": u.at, "author_id": u.author_id, "note": u.note, "status": u.status,
                         "severity": u.severity} for u in ups],
            "links": [{"entity_type": x.entity_type, "entity_id": x.entity_id} for x in links]}


@router.post("/incidents/{incident_id}/updates", status_code=201)
def update_incident(incident_id: int, body: IncidentUpdateIn, p: Principal = Depends(require("ops.incident.manage")),
                    db: Session = Depends(get_db)):
    i = db.get(Incident, incident_id)
    if i is None:
        raise HTTPException(404, "Incident not found")
    if i.lead_unit_id and not p.can("ops.incident.manage", i.lead_unit_id):
        raise forbid()
    if i.status == "resolved":
        raise HTTPException(409, "Incident is resolved; open a new one if the situation recurs.")
    if body.status:
        i.status = body.status
        if body.status == "resolved":
            i.resolved_at = utcnow()
    if body.severity:
        i.severity = body.severity
    db.add(IncidentUpdate(incident_id=i.id, author_id=p.id, note=body.note, status=body.status, severity=body.severity))
    audit.record(db, actor=p, action="incident.update", entity_type="incident", entity_id=i.id,
                 summary=f"{i.ref}: {body.note[:150]}", data={"status": body.status, "severity": body.severity})
    db.commit()
    return get_incident(incident_id, p, db)


@router.post("/incidents/{incident_id}/links", status_code=201)
def link_incident(incident_id: int, body: LinkIn, p: Principal = Depends(require("ops.incident.manage")),
                  db: Session = Depends(get_db)):
    if db.get(Incident, incident_id) is None:
        raise HTTPException(404, "Incident not found")
    model = {"service_request": ServiceRequest, "violation": Violation, "project": Project}[body.entity_type]
    if db.get(model, body.entity_id) is None:
        raise HTTPException(404, f"{body.entity_type} not found")
    if not db.get(IncidentLink, (incident_id, body.entity_type, body.entity_id)):
        db.add(IncidentLink(incident_id=incident_id, entity_type=body.entity_type, entity_id=body.entity_id))
        db.commit()
    return {"ok": True}


@router.get("/incidents/{incident_id}/nearby")
def nearby(incident_id: int, radius_m: int = Query(1000, ge=50, le=20000), p: Principal = Depends(require("ops.read")),
           db: Session = Depends(get_db)):
    """Open requests and facilities within a radius – for linking and situational awareness."""
    i = db.get(Incident, incident_id)
    if i is None:
        raise HTTPException(404, "Incident not found")
    dist = func.ST_DistanceSphere
    out: dict = {"facilities": [], "requests": []}
    for f, d in db.execute(select(Facility, dist(Facility.geom, i.geom)).where(dist(Facility.geom, i.geom) <= radius_m)
                           .order_by(dist(Facility.geom, i.geom))):
        out["facilities"].append({"id": f.id, "kind": f.kind, "name_ar": f.name_ar, "name_en": f.name_en,
                                  "distance_m": round(d)})
    if p.has_any("services.read"):
        scope = p.unit_scope("services.read")
        for r, d in db.execute(select(ServiceRequest, dist(ServiceRequest.geom, i.geom)).where(
                dist(ServiceRequest.geom, i.geom) <= radius_m, ServiceRequest.status.in_(("open", "in_progress")),
                ServiceRequest.unit_id.in_(scope)).order_by(dist(ServiceRequest.geom, i.geom)).limit(100)):
            out["requests"].append({"id": r.id, "ref": r.ref, "kind": r.kind, "distance_m": round(d)})
    return out
