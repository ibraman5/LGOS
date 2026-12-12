"""Request dependencies: session authentication, CSRF, permission and module guards."""

from __future__ import annotations

from datetime import timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.authz import Principal, build_principal
from app.core.models import ModuleState, User, UserSession
from app.core.registry import MODULES
from app.core.security import token_hash, tokens_equal
from app.db import get_db, utcnow

SESSION_COOKIE = "lgos_session"
CSRF_COOKIE = "lgos_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def client_ip(request: Request) -> str:
    # Behind Nginx, uvicorn --proxy-headers sets request.client from X-Forwarded-For (trusted proxy only).
    return request.client.host if request.client else "unknown"


def _load_session(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    s = db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token)))
    if s is None or s.revoked_at is not None:
        return None
    now = utcnow()
    idle = timedelta(minutes=get_settings().session_idle_minutes)
    if now >= s.expires_at or now - s.last_seen_at > idle:
        s.revoked_at = now
        db.commit()
        return None
    return s


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    s = _load_session(request, db)
    if s is None or s.pending_mfa:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    if request.method not in SAFE_METHODS:
        header = request.headers.get(CSRF_HEADER, "")
        if not header or not tokens_equal(token_hash(header), s.csrf_hash):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF token missing or invalid.")
    user = db.get(User, s.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account disabled.")
    now = utcnow()
    if (now - s.last_seen_at).total_seconds() > 30:  # throttle writes
        s.last_seen_at = now
        db.commit()
    return build_principal(db, user, mfa_passed=s.mfa_passed, session_id=s.id, ip=client_ip(request))


def require(*perms: str):
    """User must hold at least one of `perms` somewhere (resource-level checks happen in the handler)."""

    def _dep(p: Principal = Depends(current_principal)) -> Principal:
        if not any(p.has_any(perm) for perm in perms):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires permission: {' or '.join(perms)}")
        return p

    return _dep


def enabled_modules(db: Session) -> set[str]:
    rows = db.scalars(select(ModuleState).where(ModuleState.enabled.is_(True))).all()
    return {r.key for r in rows} | {k for k, m in MODULES.items() if m.core}


def require_module(key: str):
    def _dep(db: Session = Depends(get_db)) -> None:
        if key not in enabled_modules(db):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Module '{key}' is not enabled for this government.")

    return _dep


def forbid(msg: str = "You do not have access to this resource.") -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, msg)
