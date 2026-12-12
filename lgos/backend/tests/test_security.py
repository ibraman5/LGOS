"""Authentication, sessions, CSRF, MFA, lockout, rate limits, audit immutability, injection safety."""

from datetime import timedelta

import pyotp
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core import audit
from app.core.models import AuditEvent, Role, User
from app.db import utcnow


def test_login_logout_and_session_cookie_flags(as_user):
    s = as_user()
    r = s.post("/api/auth/login", json={"username": "governor", "password": "Demo#Valley2026"})
    assert r.status_code == 200
    cookie = r.headers.get_list("set-cookie")
    sess = next(c for c in cookie if c.startswith("lgos_session="))
    assert "HttpOnly" in sess and "Secure" in sess and "samesite=strict" in sess.lower()
    s.c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert s.get("/api/auth/me").status_code == 200
    assert s.post("/api/auth/logout").status_code == 200
    assert s.get("/api/auth/me").status_code == 401


def test_wrong_password_and_lockout(as_user, db):
    s = as_user()
    for _ in range(5):
        assert s.post("/api/auth/login", json={"username": "planner", "password": "wrong"}).status_code == 401
    r = s.post("/api/auth/login", json={"username": "planner", "password": "Demo#Valley2026"})
    assert r.status_code == 423
    # unknown users get the same answer as wrong passwords
    assert s.post("/api/auth/login", json={"username": "nobody", "password": "x"}).json()["detail"] == \
        "Incorrect username or password."


def test_csrf_required_on_state_changes(as_user):
    s = as_user("governor")
    token = s.c.headers.pop("X-CSRF-Token")
    r = s.post("/api/memory/lessons", json={"title": "t", "body": "b"})
    assert r.status_code == 403 and "CSRF" in r.text
    s.c.headers["X-CSRF-Token"] = "forged"
    assert s.post("/api/memory/lessons", json={"title": "t", "body": "b"}).status_code == 403
    s.c.headers["X-CSRF-Token"] = token
    assert s.get("/api/auth/me").status_code == 200  # safe methods don't need it


def test_mfa_setup_and_login(as_user):
    s = as_user("planner")
    secret = s.post("/api/auth/mfa/setup").json()["secret"]
    r = s.post("/api/auth/mfa/enable", json={"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200
    s2 = as_user()
    r = s2.post("/api/auth/login", json={"username": "planner", "password": "Demo#Valley2026"})
    assert r.json() == {"mfa_required": True}
    assert s2.get("/api/auth/me").status_code == 401  # half-authenticated session is not a session
    assert s2.post("/api/auth/mfa", json={"code": "000000"}).status_code == 401
    r = s2.post("/api/auth/mfa", json={"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200
    s2.c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert s2.get("/api/auth/me").json()["user"]["mfa_enabled"] is True


def test_roles_requiring_mfa_are_inactive_without_it(as_user, db):
    role = db.scalar(select(Role).where(Role.key == "governor"))
    role.require_mfa = True
    db.commit()
    s = as_user("governor")
    me = s.get("/api/auth/me").json()
    assert "governor" in me["mfa_needed_for_roles"]
    assert "org.restructure.approve" not in me["permissions"]


def test_password_policy(as_user):
    admin = as_user("admin")
    r = admin.post("/api/admin/users", json={"username": "weak", "full_name": "Weak Password", "password": "short"})
    assert r.status_code == 422
    r = admin.post("/api/admin/users", json={"username": "newuser", "full_name": "New User",
                                             "password": "Valley#Strong2026x"})
    assert r.status_code == 201


def test_login_rate_limit(app, as_user, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "login_rate_per_minute", 3)
    s = as_user()
    codes = [s.post("/api/auth/login", json={"username": f"u{i}", "password": "x"}).status_code for i in range(5)]
    assert 429 in codes


def test_security_headers(as_user):
    r = as_user("governor").get("/api/auth/me")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Request-ID"]


def test_audit_log_cannot_be_modified_and_tampering_is_detected(db, db_url):
    with pytest.raises(DBAPIError):
        db.execute(text("UPDATE audit_events SET summary = 'rewritten'"))
        db.commit()
    db.rollback()
    with pytest.raises(DBAPIError):
        db.execute(text("DELETE FROM audit_events"))
        db.commit()
    db.rollback()
    assert audit.verify_chain(db)["valid"]
    # a DBA bypassing the trigger is still caught by the hash chain
    db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update"))
    first = db.scalar(select(AuditEvent.id).order_by(AuditEvent.id))
    db.execute(text("UPDATE audit_events SET summary = 'tampered' WHERE id = :i"), {"i": first})
    db.commit()
    r = audit.verify_chain(db)
    assert r["valid"] is False and r["broken_at_id"] == first


def test_injection_strings_are_data_not_sql(as_user):
    s = as_user("governor")
    for q in ["' OR 1=1 --", "x'); DROP TABLE decisions; --", "%' UNION SELECT password_hash FROM users --"]:
        r = s.get("/api/memory/search", params={"q": q})
        assert r.status_code == 200
        assert "password_hash" not in r.text
    assert s.get("/api/memory/decisions").status_code == 200


def test_expired_and_revoked_assignments_do_not_grant(as_user, db):
    from app.core.models import RoleAssignment
    planner = db.scalar(select(User).where(User.username == "planner"))
    a = db.scalar(select(RoleAssignment).where(RoleAssignment.user_id == planner.id))
    a.valid_until = utcnow() - timedelta(minutes=1)
    db.commit()
    assert as_user("planner").get("/api/projects").status_code == 403


def test_deactivated_user_loses_sessions(as_user, db):
    s = as_user("planner")
    assert s.get("/api/auth/me").status_code == 200
    admin = as_user("admin")
    uid = db.scalar(select(User.id).where(User.username == "planner"))
    assert admin.post(f"/api/admin/users/{uid}/active", params={"active": False}).status_code == 200
    assert s.get("/api/auth/me").status_code == 401
