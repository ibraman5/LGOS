"""Reports API: preview, export (CSV/XLSX/PDF), schedules and generated files."""

from __future__ import annotations

import hashlib
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit, files
from app.core.authz import Principal
from app.core.deps import enabled_modules, forbid, require, require_module
from app.core.models import GovernmentProfile, User
from app.db import get_db, jsonable, utcnow
from app.reports.catalog import REPORTS, ReportDef, visible_reports
from app.reports.exporters import render
from app.reports.models import GeneratedReport, ReportSchedule

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(require_module("reports"))])
FREQ = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}


def _report(db: Session, p: Principal, key: str) -> ReportDef:
    r = REPORTS.get(key)
    if r is None or r.module not in enabled_modules(db):
        raise HTTPException(404, "Unknown report")
    if not any(p.has_any(x) for x in r.permissions):
        raise forbid()
    return r


def build(db: Session, p: Principal, r: ReportDef, params: dict, loc: str) -> tuple[list[dict], dict, dict]:
    rows, summary = r.build(db, p, params)
    prof = db.scalar(select(GovernmentProfile))
    gov = (prof.name_ar if loc == "ar" else prof.name_en) if prof else ""
    meta = {"subtitle": f"{gov} · {utcnow():%Y-%m-%d %H:%M} UTC · {p.full_name}", "demo": bool(prof and prof.is_demo)}
    return rows, summary, meta


@router.get("")
def catalog(db: Session = Depends(get_db), p: Principal = Depends(require("reports.use"))):
    return [{"key": r.key, "title_ar": r.title_ar, "title_en": r.title_en, "module": r.module,
             "columns": [{"key": c.key, "ar": c.ar, "en": c.en, "kind": c.kind} for c in r.columns]}
            for r in visible_reports(p, enabled_modules(db))]


@router.get("/{key}/data")
def preview(key: str, year: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("reports.use"))):
    r = _report(db, p, key)
    rows, summary, _ = build(db, p, r, {"year": year}, "ar")
    return jsonable({"rows": rows[:500], "total_rows": len(rows), "summary": summary})


@router.get("/{key}/export")
def export(key: str, fmt: str = Query("xlsx", pattern="^(csv|xlsx|pdf)$"), locale: str = Query("ar", pattern="^(ar|en)$"),
           year: int | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("reports.use"))):
    r = _report(db, p, key)
    rows, _, meta = build(db, p, r, {"year": year}, locale)
    data, ctype = render(r, rows, fmt, locale, meta)
    audit.record(db, actor=p, action="report.export", entity_type="report", entity_id=key,
                 summary=f"Exported {key} as {fmt} ({len(rows)} rows)", ip=p.ip)
    db.commit()
    name = f"{key}-{utcnow():%Y%m%d}.{fmt}"
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- schedules
class ScheduleIn(BaseModel):
    report_key: str
    fmt: str = Field("xlsx", pattern="^(csv|xlsx|pdf)$")
    frequency: str = Field("weekly", pattern="^(daily|weekly|monthly)$")
    locale: str = Field("ar", pattern="^(ar|en)$")
    params: dict = {}


def sched_out(s: ReportSchedule) -> dict:
    return {k: getattr(s, k) for k in ("id", "report_key", "fmt", "frequency", "locale", "params", "active", "next_run_at",
                                       "last_run_at", "last_error")}


@router.get("/schedules/mine")
def my_schedules(db: Session = Depends(get_db), p: Principal = Depends(require("reports.schedule"))):
    return [sched_out(s) for s in db.scalars(select(ReportSchedule).where(ReportSchedule.owner_id == p.id))]


@router.post("/schedules", status_code=201)
def create_schedule(body: ScheduleIn, db: Session = Depends(get_db), p: Principal = Depends(require("reports.schedule"))):
    _report(db, p, body.report_key)
    s = ReportSchedule(owner_id=p.id, report_key=body.report_key, fmt=body.fmt, frequency=body.frequency, locale=body.locale,
                       params=body.params, next_run_at=utcnow() + timedelta(minutes=1))
    db.add(s)
    db.flush()
    audit.record(db, actor=p, action="report.schedule", entity_type="report_schedule", entity_id=s.id,
                 summary=f"Scheduled {body.report_key} {body.frequency} as {body.fmt}", ip=p.ip)
    db.commit()
    return sched_out(s)


@router.delete("/schedules/{sid}")
def delete_schedule(sid: int, db: Session = Depends(get_db), p: Principal = Depends(require("reports.schedule"))):
    s = db.get(ReportSchedule, sid)
    if s is None or s.owner_id != p.id:
        raise HTTPException(404, "Not found")
    s.active = False
    db.commit()
    return {"ok": True}


@router.get("/generated/mine")
def my_generated(db: Session = Depends(get_db), p: Principal = Depends(require("reports.use"))):
    return [{"id": g.id, "report_key": g.report_key, "fmt": g.fmt, "filename": g.filename, "size": g.size, "rows": g.rows,
             "created_at": g.created_at}
            for g in db.scalars(select(GeneratedReport).where(GeneratedReport.owner_id == p.id)
                                .order_by(GeneratedReport.created_at.desc()).limit(50))]


@router.get("/generated/{gid}")
def download_generated(gid: int, db: Session = Depends(get_db), p: Principal = Depends(require("reports.use"))):
    g = db.get(GeneratedReport, gid)
    if g is None or g.owner_id != p.id:
        raise HTTPException(404, "Not found")
    from app.reports.exporters import EXPORTERS
    return Response(files.load(g.storage_key), media_type=EXPORTERS[g.fmt][0],
                    headers={"Content-Disposition": f'attachment; filename="{g.filename}"'})


def run_schedule(db: Session, s: ReportSchedule) -> GeneratedReport | None:
    """Run one schedule as its owner (permissions evaluated now, not when it was created)."""
    from app.core.authz import build_principal
    from app.core.notify import notify
    owner = db.get(User, s.owner_id)
    s.last_run_at = utcnow()
    s.next_run_at = utcnow() + FREQ[s.frequency]
    if owner is None or not owner.is_active:
        s.active, s.last_error = False, "owner account disabled"
        return None
    p = build_principal(db, owner, mfa_passed=owner.mfa_enabled)
    r = REPORTS.get(s.report_key)
    if r is None or r.module not in enabled_modules(db) or not any(p.has_any(x) for x in r.permissions):
        s.active, s.last_error = False, "owner no longer has access to this report"
        return None
    rows, _, meta = build(db, p, r, s.params or {}, s.locale)
    data, _ = render(r, rows, s.fmt, s.locale, meta)
    key, digest = files.store(data, "reports")
    g = GeneratedReport(owner_id=owner.id, schedule_id=s.id, report_key=r.key, fmt=s.fmt,
                        filename=f"{r.key}-{utcnow():%Y%m%d-%H%M}.{s.fmt}", storage_key=key, size=len(data),
                        sha256=hashlib.sha256(data).hexdigest() if digest is None else digest, rows=len(rows))
    db.add(g)
    s.last_error = None
    notify(db, [owner.id], f"Report ready: {r.title_en}", link="/reports")
    return g
