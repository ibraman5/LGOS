"""Test harness: real PostgreSQL + PostGIS.

A template database is migrated with Alembic and loaded with the demo data once per session. Each test
gets its own copy (CREATE DATABASE … TEMPLATE), so tests are isolated and can execute restructurings.

Configure the server with LGOS_TEST_PG (default: postgresql+psycopg://postgres@/?host=/tmp&port=5433).
"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

os.environ.setdefault("LGOS_ENV", "test")
os.environ.setdefault("LGOS_JSON_LOGS", "false")
os.environ.setdefault("LGOS_LOG_LEVEL", "WARNING")
os.environ.setdefault("LGOS_LOGIN_RATE_PER_MINUTE", "1000")

BASE = os.environ.get("LGOS_TEST_PG", "postgresql+psycopg://postgres@/{db}?host=/tmp&port=5433")
TEMPLATE = "lgos_tpl"
PASSWORD = "Demo#Valley2026"
_counter = itertools.count()
ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("LGOS_UPLOAD_DIR", str(ROOT / ".test-uploads"))


def url(db: str) -> str:
    return BASE.format(db=db)


def admin_exec(sql: str) -> None:
    eng = create_engine(url("postgres"), isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(sql))
    eng.dispose()


@pytest.fixture(scope="session")
def template_db():
    admin_exec(f"DROP DATABASE IF EXISTS {TEMPLATE} WITH (FORCE)")
    admin_exec(f"CREATE DATABASE {TEMPLATE}")
    env = {**os.environ, "LGOS_DATABASE_URL": url(TEMPLATE)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True,
                   capture_output=True)
    r = subprocess.run([sys.executable, "-m", "app.cli", "seed-demo"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    yield TEMPLATE


@pytest.fixture
def db_url(template_db):
    name = f"lgos_t{os.getpid()}_{next(_counter)}"
    admin_exec(f"CREATE DATABASE {name} TEMPLATE {template_db}")
    yield url(name)
    from app import db as dbmod
    if dbmod._engine is not None:
        dbmod._engine.dispose()
    admin_exec(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def app(db_url):
    from app.core import ratelimit
    from app.main import create_app
    ratelimit.reset()
    return create_app(db_url)


class Session:
    """A browser-like client for one user (own cookie jar, CSRF header after login)."""

    def __init__(self, app, username: str | None = None):
        self.c = TestClient(app, base_url="https://testserver")
        self.c.__enter__()
        if username:
            self.login(username)

    def login(self, username: str, password: str = PASSWORD):
        r = self.c.post("/api/auth/login", json={"username": username, "password": password})
        assert r.status_code == 200, r.text
        if r.json().get("csrf_token"):
            self.c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        return r

    def __getattr__(self, name):
        return getattr(self.c, name)


@pytest.fixture
def as_user(app):
    made = []

    def _make(username: str | None = None) -> Session:
        s = Session(app, username)
        made.append(s)
        return s

    yield _make
    for s in made:
        s.c.__exit__(None, None, None)


@pytest.fixture
def db(db_url, app):
    from app.db import session_factory
    s = session_factory()()
    yield s
    s.close()


def unit_id(db, code: str) -> int:
    from sqlalchemy import select

    from app.org.models import OrgUnit
    return db.scalar(select(OrgUnit.id).where(OrgUnit.code == code))
