"""Tamper-evident audit log.

Each event stores SHA-256(prev_hash + canonical event). Events are appended under a transaction-scoped
advisory lock so the chain stays linear across workers. A database trigger (migration 0001) rejects
UPDATE/DELETE on the table, so ordinary users – and the application itself – cannot rewrite history.
`verify_chain` recomputes every hash and reports the first break.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.models import AuditEvent
from app.db import utcnow

GENESIS = "0" * 64
_LOCK_KEY = 7_220_001  # arbitrary constant for pg_advisory_xact_lock


def _default(o: Any):
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, Decimal):
        return str(o)
    return str(o)


def canonical(ev: AuditEvent) -> str:
    body = {
        "at": ev.at.astimezone(UTC).isoformat(), "actor_id": ev.actor_id, "action": ev.action, "entity_type": ev.entity_type,
        "entity_id": ev.entity_id, "summary": ev.summary, "data": ev.data, "justification": ev.justification,
        "approved_by": ev.approved_by, "sensitivity": ev.sensitivity,
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, default=_default, separators=(",", ":"))


def _hash(prev: str, ev: AuditEvent) -> str:
    return hashlib.sha256((prev + canonical(ev)).encode()).hexdigest()


def record(db: Session, *, actor=None, action: str, summary: str, entity_type: str | None = None,
           entity_id: Any = None, data: dict | None = None, justification: str | None = None,
           approved_by: int | None = None, sensitive: bool = False, ip: str | None = None) -> AuditEvent:
    """Append an event in the caller's transaction (committed together with the change it describes)."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    prev = db.scalar(select(AuditEvent.hash).order_by(AuditEvent.id.desc()).limit(1)) or GENESIS
    ev = AuditEvent(
        at=utcnow(),
        actor_id=getattr(actor, "id", actor), actor_name=getattr(actor, "full_name", None),
        action=action, entity_type=entity_type, entity_id=None if entity_id is None else str(entity_id),
        summary=summary, data=json.loads(json.dumps(data or {}, default=_default)),
        justification=justification, approved_by=approved_by,
        sensitivity="sensitive" if sensitive else "normal", ip=ip, prev_hash=prev,
    )
    ev.hash = _hash(prev, ev)
    db.add(ev)
    db.flush()
    return ev


def verify_chain(db: Session, batch: int = 2000) -> dict:
    prev = GENESIS
    checked = 0
    last_id = 0
    while True:
        rows = db.scalars(select(AuditEvent).where(AuditEvent.id > last_id).order_by(AuditEvent.id).limit(batch)).all()
        if not rows:
            break
        for ev in rows:
            if ev.prev_hash != prev or _hash(prev, ev) != ev.hash:
                return {"valid": False, "checked": checked, "broken_at_id": ev.id,
                        "reason": "prev_hash mismatch" if ev.prev_hash != prev else "content hash mismatch"}
            prev = ev.hash
            checked += 1
            last_id = ev.id
    return {"valid": True, "checked": checked, "head": prev}
