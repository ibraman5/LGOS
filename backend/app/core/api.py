"""Core HTTP API: authentication, identity administration, roles, delegation, modules, audit, settings."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import PUBLIC_SETTINGS, get_settings
from app.core import audit, ratelimit
from app.core.authz import Principal
from app.core.deps import (
    SESSION_COOKIE,
    client_ip,
    current_principal,
    enabled_modules,
    require,
)
from app.core.models import (
    AuditEvent,
    GovernmentProfile,
    ModuleState,
    Notification,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    User,
    UserSession,
)
from app.core.registry import IMPLEMENTED, MODULES
from app.core.schemas import (
    AssignmentIn,
    DelegationIn,
    LoginIn,
    MfaIn,
    ModuleToggle,
    PasswordChangeIn,
    ProfileIn,
    RoleIn,
    RoleUpdate,
    UnitTypeIn,
    UserIn,
)
from app.core.security import (
    hash_password,
    needs_rehash,
    new_totp_secret,
    password_problems,
    token_hash,
    totp_uri,
    verify_password,
    verify_totp,
)
from app.core.service import clear_cookies, create_session, set_module
from app.db import get_db, utcnow
from app.org.models import OrgUnit, OrgUnitType

router = APIRouter(prefix="/api")


# ---------------------------------------------------------------- authentication
@router.post("/auth/login", tags=["auth"])
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    ip = client_ip(request)
    ratelimit.hit(f"login:{ip}", s.login_rate_per_minute)
    ratelimit.hit(f"login-user:{body.username.lower()}", s.login_rate_per_minute)
    user = db.scalar(select(User).where(func.lower(User.username) == body.username.lower()))
    now = utcnow()
    if user and user.locked_until and user.locked_until > now:
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after failed attempts.")
    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or not user or not user.is_active:
        if user:
            user.failed_logins += 1
            if user.failed_logins >= s.max_failed_logins:
                user.locked_until = now + timedelta(minutes=s.lockout_minutes)
                user.failed_logins = 0
            audit.record(db, actor=None, action="auth.login_failed", entity_type="user", entity_id=user.id,
                         summary=f"Failed sign-in for {user.username}", ip=ip, sensitive=True)
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password.")
    user.failed_logins = 0
    user.locked_until = None
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    if user.mfa_enabled:
        create_session(db, user, response, ip=ip, ua=request.headers.get("user-agent"),
                       mfa_passed=False, pending_mfa=True)
        db.commit()
        return {"mfa_required": True}
    user.last_login_at = now
    csrf = create_session(db, user, response, ip=ip, ua=request.headers.get("user-agent"),
                          mfa_passed=False, pending_mfa=False)
    audit.record(db, actor=user, action="auth.login", entity_type="user", entity_id=user.id,
                 summary=f"{user.username} signed in", ip=ip)
    db.commit()
    return {"mfa_required": False, "csrf_token": csrf}


@router.post("/auth/mfa", tags=["auth"])
def verify_mfa(body: MfaIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    ratelimit.hit(f"mfa:{ip}", 10)
    token = request.cookies.get(SESSION_COOKIE)
    s = db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token or "")))
    if not s or not s.pending_mfa or s.revoked_at or s.expires_at <= utcnow():
        raise HTTPException(401, "Sign in first.")
    user = db.get(User, s.user_id)
    if not verify_totp(user.mfa_secret, body.code):
        audit.record(db, actor=user, action="auth.mfa_failed", entity_type="user", entity_id=user.id,
                     summary="Wrong MFA code", ip=ip, sensitive=True)
        db.commit()
        raise HTTPException(401, "Invalid code.")
    s.revoked_at = utcnow()  # rotate session on privilege change
    user.last_login_at = utcnow()
    csrf = create_session(db, user, response, ip=ip, ua=request.headers.get("user-agent"),
                          mfa_passed=True, pending_mfa=False)
    audit.record(db, actor=user, action="auth.login", entity_type="user", entity_id=user.id,
                 summary=f"{user.username} signed in with MFA", ip=ip)
    db.commit()
    return {"csrf_token": csrf}


@router.post("/auth/logout", tags=["auth"])
def logout(response: Response, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    s = db.get(UserSession, p.session_id)
    if s:
        s.revoked_at = utcnow()
    db.commit()
    clear_cookies(response)
    return {"ok": True}


@router.get("/auth/me", tags=["auth"])
def me(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    prof = db.scalar(select(GovernmentProfile))
    held = [{"assignment_id": g.assignment_id, "role": g.role_key, "scope_unit_id": g.scope_unit_id,
             "scope_district_id": g.scope_district_id, "valid_until": g.valid_until, "delegated": g.delegated}
            for g in p.grants]
    mfa_roles = db.scalars(select(Role.key).join(RoleAssignment).where(
        RoleAssignment.user_id == p.id, RoleAssignment.revoked_at.is_(None), Role.require_mfa.is_(True))).all()
    s = get_settings()
    unread = db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == p.id, Notification.read_at.is_(None))) or 0
    return {
        "user": {"id": p.user.id, "username": p.user.username, "full_name": p.user.full_name,
                 "locale": p.user.locale, "mfa_enabled": p.user.mfa_enabled, "home_unit_id": p.user.home_unit_id},
        "permissions": sorted(p.permissions),
        "grants": held,
        "mfa_needed_for_roles": [] if p.mfa_passed else list(mfa_roles),
        "modules": sorted(enabled_modules(db)),
        "government": None if prof is None else {
            "name_ar": prof.name_ar, "name_en": prof.name_en, "gov_type": prof.gov_type, "level": prof.level,
            "currency": prof.currency, "is_demo": prof.is_demo, "default_locale": prof.default_locale,
            "jurisdictions": prof.jurisdictions},
        "settings": {k: getattr(s, k) for k in PUBLIC_SETTINGS},
        "unread_notifications": unread,
    }


@router.post("/auth/mfa/setup", tags=["auth"])
def mfa_setup(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    if p.user.mfa_enabled:
        raise HTTPException(409, "MFA is already enabled.")
    p.user.mfa_secret = new_totp_secret()
    db.commit()
    return {"secret": p.user.mfa_secret, "otpauth_uri": totp_uri(p.user.mfa_secret, p.user.username)}


@router.post("/auth/mfa/enable", tags=["auth"])
def mfa_enable(body: MfaIn, response: Response, request: Request, p: Principal = Depends(current_principal),
               db: Session = Depends(get_db)):
    if not verify_totp(p.user.mfa_secret, body.code):
        raise HTTPException(400, "Invalid code; scan the QR again and retry.")
    p.user.mfa_enabled = True
    old = db.get(UserSession, p.session_id)
    old.revoked_at = utcnow()
    csrf = create_session(db, p.user, response, ip=client_ip(request), ua=request.headers.get("user-agent"),
                          mfa_passed=True, pending_mfa=False)
    audit.record(db, actor=p, action="auth.mfa_enabled", entity_type="user", entity_id=p.id, summary="MFA enabled")
    db.commit()
    return {"csrf_token": csrf}


@router.post("/auth/password", tags=["auth"])
def change_password(body: PasswordChangeIn, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, p.user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    problems = password_problems(body.new_password, get_settings().password_min_length, p.user.username)
    if problems:
        raise HTTPException(422, {"password": problems})
    p.user.password_hash = hash_password(body.new_password)
    for s in db.scalars(select(UserSession).where(UserSession.user_id == p.id, UserSession.id != p.session_id,
                                                  UserSession.revoked_at.is_(None))):
        s.revoked_at = utcnow()  # sign out other sessions
    audit.record(db, actor=p, action="auth.password_changed", entity_type="user", entity_id=p.id,
                 summary="Password changed", sensitive=True)
    db.commit()
    return {"ok": True}


@router.get("/notifications", tags=["auth"])
def notifications(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.user_id == p.id)
                      .order_by(Notification.id.desc()).limit(50)).all()
    return [{"id": n.id, "title": n.title, "body": n.body, "link": n.link, "created_at": n.created_at,
             "read": n.read_at is not None} for n in rows]


@router.post("/notifications/read", tags=["auth"])
def notifications_read(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == p.id, Notification.read_at.is_(None))):
        n.read_at = utcnow()
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- users
def _user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "is_active": u.is_active,
            "mfa_enabled": u.mfa_enabled, "locale": u.locale, "home_unit_id": u.home_unit_id,
            "last_login_at": u.last_login_at, "locked": bool(u.locked_until and u.locked_until > utcnow())}


@router.get("/admin/users", tags=["admin"])
def list_users(q: str | None = None, p: Principal = Depends(require("admin.users", "admin.roles", "admin.delegate")),
               db: Session = Depends(get_db)):
    stmt = select(User).order_by(User.full_name)
    if q:
        stmt = stmt.where(or_(User.full_name.ilike(f"%{q}%"), User.username.ilike(f"%{q}%")))
    return [_user_out(u) for u in db.scalars(stmt.limit(500))]


@router.post("/admin/users", status_code=201, tags=["admin"])
def create_user(body: UserIn, p: Principal = Depends(require("admin.users")), db: Session = Depends(get_db)):
    problems = password_problems(body.password, get_settings().password_min_length, body.username)
    if problems:
        raise HTTPException(422, {"password": problems})
    if db.scalar(select(User).where(func.lower(User.username) == body.username.lower())):
        raise HTTPException(409, "Username already exists.")
    u = User(username=body.username, full_name=body.full_name, email=body.email,
             password_hash=hash_password(body.password), locale=body.locale, home_unit_id=body.home_unit_id)
    db.add(u)
    db.flush()
    audit.record(db, actor=p, action="user.create", entity_type="user", entity_id=u.id,
                 summary=f"User {u.username} created", sensitive=True)
    db.commit()
    return _user_out(u)


@router.post("/admin/users/{user_id}/active", tags=["admin"])
def set_user_active(user_id: int, active: bool, p: Principal = Depends(require("admin.users")),
                    db: Session = Depends(get_db)):
    u = db.get(User, user_id) or _404("user")
    if u.id == p.id and not active:
        raise HTTPException(409, "You cannot deactivate your own account.")
    u.is_active = active
    if not active:
        for s in db.scalars(select(UserSession).where(UserSession.user_id == u.id, UserSession.revoked_at.is_(None))):
            s.revoked_at = utcnow()
    audit.record(db, actor=p, action="user.activate" if active else "user.deactivate", entity_type="user",
                 entity_id=u.id, summary=f"User {u.username} {'activated' if active else 'deactivated'}", sensitive=True)
    db.commit()
    return _user_out(u)


def _404(what: str):
    raise HTTPException(404, f"{what} not found")


# ---------------------------------------------------------------- roles & permissions
@router.get("/admin/permissions", tags=["admin"])
def list_permissions(p: Principal = Depends(require("admin.roles")), db: Session = Depends(get_db)):
    return [{"key": x.key, "module": x.module_key, "ar": x.description_ar, "en": x.description_en,
             "sensitive": x.is_sensitive} for x in db.scalars(select(Permission).order_by(Permission.key))]


def _role_out(r: Role) -> dict:
    return {"id": r.id, "key": r.key, "name_ar": r.name_ar, "name_en": r.name_en, "description": r.description,
            "is_system": r.is_system, "require_mfa": r.require_mfa, "domain": r.domain,
            "permissions": sorted(r.permission_keys)}


@router.get("/admin/roles", tags=["admin"])
def list_roles(p: Principal = Depends(require("admin.roles", "admin.users", "admin.delegate")),
               db: Session = Depends(get_db)):
    return [_role_out(r) for r in db.scalars(select(Role).order_by(Role.id))]


def _check_perm_keys(db: Session, keys: list[str]) -> None:
    known = set(db.scalars(select(Permission.key)).all())
    unknown = sorted(set(keys) - known)
    if unknown:
        raise HTTPException(422, {"unknown_permissions": unknown})


@router.post("/admin/roles", status_code=201, tags=["admin"])
def create_role(body: RoleIn, p: Principal = Depends(require("admin.roles")), db: Session = Depends(get_db)):
    _check_perm_keys(db, body.permissions)
    if db.scalar(select(Role).where(Role.key == body.key)):
        raise HTTPException(409, "Role key exists.")
    r = Role(key=body.key, name_ar=body.name_ar, name_en=body.name_en, description=body.description,
             require_mfa=body.require_mfa, domain=body.domain,
             permissions=[RolePermission(permission_key=k) for k in set(body.permissions)])
    db.add(r)
    db.flush()
    audit.record(db, actor=p, action="role.create", entity_type="role", entity_id=r.id,
                 summary=f"Role {r.key} created", data={"permissions": sorted(body.permissions)}, sensitive=True)
    db.commit()
    return _role_out(r)


@router.patch("/admin/roles/{role_id}", tags=["admin"])
def update_role(role_id: int, body: RoleUpdate, p: Principal = Depends(require("admin.roles")),
                db: Session = Depends(get_db)):
    r = db.get(Role, role_id) or _404("role")
    before = _role_out(r)
    for f in ("name_ar", "name_en", "description", "require_mfa"):
        v = getattr(body, f)
        if v is not None:
            setattr(r, f, v)
    if body.permissions is not None:
        _check_perm_keys(db, body.permissions)
        if r.key == "system_admin" and "admin.roles" not in body.permissions:
            raise HTTPException(409, "The system administrator role must keep admin.roles (lock-out protection).")
        r.permissions = [RolePermission(permission_key=k) for k in sorted(set(body.permissions))]
    audit.record(db, actor=p, action="role.update", entity_type="role", entity_id=r.id,
                 summary=f"Role {r.key} updated", data={"before": before["permissions"],
                                                        "after": sorted(r.permission_keys)}, sensitive=True)
    db.commit()
    return _role_out(r)


# ---------------------------------------------------------------- assignments & delegation
def _assignment_out(a: RoleAssignment) -> dict:
    return {"id": a.id, "user_id": a.user_id, "user_name": a.user.full_name if a.user else None,
            "role_id": a.role_id, "role_key": a.role.key, "role_name_ar": a.role.name_ar,
            "role_name_en": a.role.name_en, "scope_unit_id": a.scope_unit_id,
            "include_descendants": a.include_descendants, "scope_district_id": a.scope_district_id,
            "is_unit_head": a.is_unit_head, "valid_from": a.valid_from, "valid_until": a.valid_until,
            "delegated_from_id": a.delegated_from_id, "revoked_at": a.revoked_at, "reason": a.reason,
            "active": a.active_at(utcnow())}


@router.get("/admin/assignments", tags=["admin"])
def list_assignments(user_id: int | None = None, unit_id: int | None = None, include_inactive: bool = False,
                     p: Principal = Depends(require("admin.roles", "admin.users", "admin.delegate")),
                     db: Session = Depends(get_db)):
    stmt = select(RoleAssignment).order_by(RoleAssignment.id.desc())
    if not (p.has_any("admin.roles") or p.has_any("admin.users")):
        stmt = stmt.where(or_(RoleAssignment.user_id == p.id, RoleAssignment.granted_by == p.id))
    if user_id:
        stmt = stmt.where(RoleAssignment.user_id == user_id)
    if unit_id:
        stmt = stmt.where(RoleAssignment.scope_unit_id == unit_id)
    if not include_inactive:
        stmt = stmt.where(RoleAssignment.revoked_at.is_(None))
    return [_assignment_out(a) for a in db.scalars(stmt.limit(1000))]


def _current_head(db: Session, unit_id: int) -> RoleAssignment | None:
    return db.scalar(select(RoleAssignment).where(
        RoleAssignment.scope_unit_id == unit_id, RoleAssignment.is_unit_head.is_(True),
        RoleAssignment.revoked_at.is_(None)).order_by(RoleAssignment.id.desc()))


@router.post("/admin/assignments", status_code=201, tags=["admin"])
def create_assignment(body: AssignmentIn, p: Principal = Depends(require("admin.roles")),
                      db: Session = Depends(get_db)):
    user = db.get(User, body.user_id) or _404("user")
    role = db.get(Role, body.role_id) or _404("role")
    if body.scope_unit_id and not db.get(OrgUnit, body.scope_unit_id):
        _404("unit")
    if body.valid_until and body.valid_from and body.valid_until <= body.valid_from:
        raise HTTPException(422, "valid_until must be after valid_from")
    previous_head = None
    if body.is_unit_head:
        if not body.scope_unit_id:
            raise HTTPException(422, "A unit head assignment needs scope_unit_id.")
        previous_head = _current_head(db, body.scope_unit_id)
    a = RoleAssignment(user_id=user.id, role_id=role.id, scope_unit_id=body.scope_unit_id,
                       include_descendants=body.include_descendants, scope_district_id=body.scope_district_id,
                       is_unit_head=body.is_unit_head, valid_from=body.valid_from or utcnow(),
                       valid_until=body.valid_until, granted_by=p.id, reason=body.reason)
    db.add(a)
    db.flush()
    brief_id = None
    if previous_head and previous_head.user_id != user.id:
        previous_head.revoked_at = utcnow()
        previous_head.revoked_by = p.id
        from app.memory.service import generate_handover  # head changed → institutional memory handover
        brief_id = generate_handover(db, body.scope_unit_id, outgoing_user_id=previous_head.user_id,
                                     incoming_user_id=user.id, actor=p, trigger="head_change").id
    audit.record(db, actor=p, action="assignment.create", entity_type="role_assignment", entity_id=a.id,
                 summary=f"{user.username} granted role {role.key}",
                 data={"scope_unit_id": a.scope_unit_id, "scope_district_id": a.scope_district_id,
                       "valid_until": a.valid_until, "handover_brief_id": brief_id},
                 justification=body.reason, sensitive=True)
    db.commit()
    db.refresh(a)
    out = _assignment_out(a)
    out["handover_brief_id"] = brief_id
    return out


@router.post("/admin/assignments/{assignment_id}/revoke", tags=["admin"])
def revoke_assignment(assignment_id: int, reason: str = Query(..., min_length=3),
                      p: Principal = Depends(require("admin.roles", "admin.delegate")), db: Session = Depends(get_db)):
    a = db.get(RoleAssignment, assignment_id) or _404("assignment")
    if not p.has_any("admin.roles") and a.granted_by != p.id:
        raise HTTPException(403, "You can only revoke delegations you granted.")
    if a.revoked_at:
        raise HTTPException(409, "Already revoked.")
    a.revoked_at, a.revoked_by, a.reason = utcnow(), p.id, reason
    for d in db.scalars(select(RoleAssignment).where(RoleAssignment.delegated_from_id == a.id,
                                                     RoleAssignment.revoked_at.is_(None))):
        d.revoked_at, d.revoked_by, d.reason = utcnow(), p.id, f"source revoked: {reason}"
    brief_id = None
    if a.is_unit_head and a.scope_unit_id:
        from app.memory.service import generate_handover
        brief_id = generate_handover(db, a.scope_unit_id, outgoing_user_id=a.user_id, incoming_user_id=None,
                                     actor=p, trigger="head_change").id
    audit.record(db, actor=p, action="assignment.revoke", entity_type="role_assignment", entity_id=a.id,
                 summary=f"Assignment {a.id} revoked", justification=reason, sensitive=True,
                 data={"handover_brief_id": brief_id})
    db.commit()
    return {"ok": True, "handover_brief_id": brief_id}


@router.post("/delegations", status_code=201, tags=["admin"])
def delegate(body: DelegationIn, p: Principal = Depends(require("admin.delegate")), db: Session = Depends(get_db)):
    src = db.get(RoleAssignment, body.from_assignment_id) or _404("assignment")
    now = utcnow()
    if src.user_id != p.id:
        raise HTTPException(403, "You can only delegate your own assignments.")
    if src.delegated_from_id is not None:
        raise HTTPException(409, "Delegated authority cannot be delegated again.")
    if not src.active_at(now):
        raise HTTPException(409, "Source assignment is not active.")
    if body.to_user_id == p.id:
        raise HTTPException(409, "Cannot delegate to yourself.")
    if body.valid_until <= now:
        raise HTTPException(422, "valid_until must be in the future.")
    if src.valid_until and body.valid_until > src.valid_until:
        raise HTTPException(409, "Delegation cannot outlast the original authority.")
    scope = body.scope_unit_id if body.scope_unit_id is not None else src.scope_unit_id
    if src.scope_unit_id is not None and scope != src.scope_unit_id:
        from app.core.authz import OrgIndex
        if not (src.include_descendants and src.scope_unit_id in OrgIndex.load(db).ancestors(scope)):
            raise HTTPException(409, "Delegation scope must be inside the original scope.")
    to_user = db.get(User, body.to_user_id) or _404("user")
    d = RoleAssignment(user_id=to_user.id, role_id=src.role_id, scope_unit_id=scope,
                       include_descendants=src.include_descendants, scope_district_id=src.scope_district_id,
                       valid_from=now, valid_until=body.valid_until, delegated_from_id=src.id,
                       granted_by=p.id, reason=body.reason)
    db.add(d)
    db.flush()
    db.add(Notification(user_id=to_user.id, title=f"تفويض صلاحيات من {p.full_name} / Delegation from {p.full_name}",
                        body=body.reason, link="/admin/access"))
    audit.record(db, actor=p, action="delegation.create", entity_type="role_assignment", entity_id=d.id,
                 summary=f"{p.user.username} delegated {src.role.key} to {to_user.username} until {body.valid_until:%Y-%m-%d}",
                 justification=body.reason, sensitive=True)
    db.commit()
    db.refresh(d)
    return _assignment_out(d)


# ---------------------------------------------------------------- modules
@router.get("/admin/modules", tags=["admin"])
def list_modules(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    states = {m.key: m for m in db.scalars(select(ModuleState))}
    return [{"key": k, "name_ar": m.name_ar, "name_en": m.name_en, "depends_on": list(m.depends_on),
             "core": m.core, "installed": k in IMPLEMENTED, "note": m.optional_note,
             "enabled": bool(states.get(k) and states[k].enabled),
             "changed_at": states[k].changed_at if k in states else None} for k, m in MODULES.items()]


@router.put("/admin/modules/{key}", tags=["admin"])
def toggle_module(key: str, body: ModuleToggle, p: Principal = Depends(require("admin.modules")),
                  db: Session = Depends(get_db)):
    return set_module(db, key, body.enabled, p, body.justification)


# ---------------------------------------------------------------- audit
@router.get("/audit", tags=["audit"])
def audit_list(entity_type: str | None = None, entity_id: str | None = None, action: str | None = None,
               actor_id: int | None = None, before_id: int | None = None, limit: int = Query(100, le=500),
               p: Principal = Depends(require("audit.read")), db: Session = Depends(get_db)):
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc())
    for col, val in ((AuditEvent.entity_type, entity_type), (AuditEvent.entity_id, entity_id),
                     (AuditEvent.actor_id, actor_id)):
        if val is not None:
            stmt = stmt.where(col == val)
    if action:
        stmt = stmt.where(AuditEvent.action.like(f"{action}%"))
    if before_id:
        stmt = stmt.where(AuditEvent.id < before_id)
    return [{"id": e.id, "at": e.at, "actor_id": e.actor_id, "actor_name": e.actor_name, "action": e.action,
             "entity_type": e.entity_type, "entity_id": e.entity_id, "summary": e.summary, "data": e.data,
             "justification": e.justification, "approved_by": e.approved_by, "sensitivity": e.sensitivity,
             "ip": e.ip, "hash": e.hash} for e in db.scalars(stmt.limit(limit))]


@router.get("/audit/verify", tags=["audit"])
def audit_verify(p: Principal = Depends(require("audit.read")), db: Session = Depends(get_db)):
    return audit.verify_chain(db)


# ---------------------------------------------------------------- government profile & unit types
@router.get("/settings/profile", tags=["settings"])
def get_profile(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    prof = db.scalar(select(GovernmentProfile))
    if not prof:
        return None
    return {c: getattr(prof, c) for c in ("name_ar", "name_en", "gov_type", "level", "selection_model",
                                          "jurisdictions", "fiscal_year_start_month", "currency",
                                          "default_locale", "is_demo")}


@router.put("/settings/profile", tags=["settings"])
def put_profile(body: ProfileIn, p: Principal = Depends(require("admin.settings")), db: Session = Depends(get_db)):
    prof = db.scalar(select(GovernmentProfile))
    before = None
    if prof is None:
        prof = GovernmentProfile(**body.model_dump())
        db.add(prof)
    else:
        before = {k: getattr(prof, k) for k in body.model_dump()}
        for k, v in body.model_dump().items():
            setattr(prof, k, v)
    audit.record(db, actor=p, action="settings.profile", entity_type="government_profile", entity_id=1,
                 summary="Government profile updated", data={"before": before, "after": body.model_dump()})
    db.commit()
    return get_profile(p, db)


@router.get("/settings/unit-types", tags=["settings"])
def unit_types(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return [{"key": t.key, "name_ar": t.name_ar, "name_en": t.name_en, "rank": t.rank, "kind": t.kind}
            for t in db.scalars(select(OrgUnitType).order_by(OrgUnitType.rank))]


@router.post("/settings/unit-types", status_code=201, tags=["settings"])
def add_unit_type(body: UnitTypeIn, p: Principal = Depends(require("org.manage_types")), db: Session = Depends(get_db)):
    if db.get(OrgUnitType, body.key):
        raise HTTPException(409, "Type exists.")
    db.add(OrgUnitType(**body.model_dump()))
    audit.record(db, actor=p, action="settings.unit_type", entity_type="org_unit_type", entity_id=body.key,
                 summary=f"Unit type {body.key} added")
    db.commit()
    return body.model_dump()
