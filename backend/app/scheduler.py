"""Background jobs: scheduled reports, SLA escalation, semantic index refresh.

Runs as its own container (`python -m app.cli run-scheduler`). A PostgreSQL advisory lock makes sure only one
scheduler works at a time even if several are started.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import select, text

from app.config import get_settings
from app.db import init_engine, session_factory, utcnow

log = logging.getLogger("lgos.scheduler")
LOCK = 815_342_771


def run_once() -> dict:
    from app.core.deps import enabled_modules
    from app.reports.api import run_schedule
    from app.reports.models import ReportSchedule
    from app.search import semantic
    from app.workflow.engine import escalate_overdue

    out = {"reports": 0, "escalated": 0, "indexed": 0}
    with session_factory()() as db:
        if not db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK}).scalar():
            return {"skipped": "another scheduler holds the lock"}
        try:
            mods = enabled_modules(db)
            if "reports" in mods:
                for s in db.scalars(select(ReportSchedule).where(ReportSchedule.active.is_(True),
                                                                 ReportSchedule.next_run_at <= utcnow())).all():
                    try:
                        if run_schedule(db, s):
                            out["reports"] += 1
                        db.commit()
                    except Exception as e:  # noqa: BLE001 - one bad schedule must not stop the others
                        db.rollback()
                        s = db.get(ReportSchedule, s.id)
                        s.last_error, s.next_run_at = str(e)[:500], utcnow().replace(microsecond=0)
                        db.commit()
                        log.exception("report schedule %s failed", s.id)
            if "workflow" in mods:
                out["escalated"] = escalate_overdue(db)
                db.commit()
            try:
                out["indexed"] = semantic.reindex(db).get("indexed", 0)
            except Exception:  # noqa: BLE001 - embedding endpoint down: try again next tick
                db.rollback()
                log.exception("semantic reindex failed")
        finally:
            db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK})
            db.commit()
    return out


def loop() -> None:  # pragma: no cover - long-running process
    init_engine()
    every = get_settings().scheduler_interval_seconds
    log.info("scheduler started, interval %ss", every)
    while True:
        try:
            res = run_once()
            if any(v for v in res.values() if isinstance(v, int)):
                log.info("scheduler tick", extra={"msg": str(res)})
        except Exception:  # noqa: BLE001
            log.exception("scheduler tick failed")
        time.sleep(every)
