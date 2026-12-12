"""Core services used at start-up and by the admin API."""

from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import audit
from app.core.deps import CSRF_COOKIE, SESSION_COOKIE, enabled_modules
from app.core.models import ModuleState, Permission, User, UserSession
from app.core.registry import IMPLEMENTED, MODULES, all_permissions, dependents_of, missing_dependencies
from app.core.security import new_token, token_hash
from app.db import utcnow


def sync_permissions(db: Session) -> None:
    """Make the permissions table match the module manifests (new modules register their permissions)."""
    existing = {p.key: p for p in db.scalars(select(Permission)).all()}
    for module_key, spec in all_permissions():
        p = existing.get(spec.key)
        if p is None:
            db.add(Permission(key=spec.key, module_key=module_key, description_ar=spec.ar,
                              description_en=spec.en, is_sensitive=spec.sensitive))
        else:
            p.module_key, p.description_ar, p.description_en, p.is_sensitive = module_key, spec.ar, spec.en, spec.sensitive
    db.flush()


def ensure_module_states(db: Session) -> None:
    have = {m.key for m in db.scalars(select(ModuleState)).all()}
    for key, spec in MODULES.items():
        if key not in have:
            db.add(ModuleState(key=key, enabled=spec.core or (spec.default_enabled and key in IMPLEMENTED)))
    db.flush()


def bootstrap(db: Session) -> None:
    sync_permissions(db)
    ensure_module_states(db)
    db.commit()


def set_module(db: Session, key: str, enable: bool, actor, justification: str | None) -> dict:
    if key not in MODULES:
        raise HTTPException(404, "Unknown module")
    spec = MODULES[key]
    enabled = enabled_modules(db)
    state = db.get(ModuleState, key)
    if enable:
        if key not in IMPLEMENTED:
            raise HTTPException(409, f"Module '{key}' is planned ({spec.optional_note}) and not installed yet.")
        missing = missing_dependencies(key, enabled)
        if missing:
            raise HTTPException(409, {"message": "Enable required modules first.", "missing_dependencies": missing})
    else:
        if spec.core:
            raise HTTPException(409, "Core modules cannot be disabled.")
        blockers = []
        deps = dependents_of(key, enabled)
        if deps:
            blockers.append({"type": "dependents", "modules": deps})
        if spec.open_items:
            items = spec.open_items(db)
            if items:
                blockers.append({"type": "open_items", "items": items})
        if blockers:
            raise HTTPException(409, {"message": "Resolve these before disabling. No data is deleted by disabling.",
                                      "blockers": blockers})
    state.enabled = enable
    state.changed_by = actor.id
    state.changed_at = utcnow()
    audit.record(db, actor=actor, action="module.enable" if enable else "module.disable", entity_type="module",
                 entity_id=key, summary=f"Module {key} {'enabled' if enable else 'disabled'}",
                 justification=justification)
    db.commit()
    return {"key": key, "enabled": enable}


def create_session(db: Session, user: User, response: Response, *, ip: str, ua: str | None,
                   mfa_passed: bool, pending_mfa: bool) -> str:
    s = get_settings()
    token, csrf = new_token(), new_token()
    now = utcnow()
    db.add(UserSession(token_hash=token_hash(token), csrf_hash=token_hash(csrf), user_id=user.id, created_at=now,
                       last_seen_at=now, expires_at=now + timedelta(hours=s.session_absolute_hours),
                       mfa_passed=mfa_passed, pending_mfa=pending_mfa, ip=ip, user_agent=(ua or "")[:300]))
    db.flush()
    max_age = s.session_absolute_hours * 3600
    response.set_cookie(SESSION_COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=max_age, path="/")
    # Readable by the SPA so it can echo it in X-CSRF-Token (double-submit); useless to other origins.
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=s.cookie_secure, samesite="strict",
                        max_age=max_age, path="/")
    return csrf


def clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
