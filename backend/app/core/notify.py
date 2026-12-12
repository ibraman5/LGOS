"""Shared helpers: who is responsible for a unit, and in-app notifications."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.authz import OrgIndex
from app.core.models import Notification, RoleAssignment
from app.db import utcnow


def nearest_heads(db: Session, unit_id: int, org: OrgIndex | None = None) -> list[int]:
    """Users holding an active unit-head assignment on the unit, or on its nearest ancestor that has one."""
    org = org or OrgIndex.load(db)
    now = utcnow()
    for uid in [unit_id, *org.ancestors(unit_id)]:
        rows = db.scalars(select(RoleAssignment).where(
            RoleAssignment.scope_unit_id == uid, RoleAssignment.is_unit_head.is_(True),
            RoleAssignment.revoked_at.is_(None))).all()
        heads = sorted({a.user_id for a in rows if a.active_at(now)})
        if heads:
            return heads
    return []


def notify(db: Session, user_ids: list[int] | set[int], title: str, body: str | None = None, link: str | None = None) -> None:
    for uid in set(user_ids):
        db.add(Notification(user_id=uid, title=title[:300], body=body, link=link))
