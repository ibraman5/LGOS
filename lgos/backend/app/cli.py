"""Administrative command line.

  python -m app.cli create-admin --username admin --full-name "System Administrator"   (prompts for password)
  python -m app.cli seed-demo           load the fictional demo government (refuses on real data)
  python -m app.cli verify-audit        recompute the audit hash chain
  python -m app.cli sync                sync permission catalogue and module states (also runs at start-up)
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from sqlalchemy import select

from app import models  # noqa: F401
from app.config import get_settings
from app.core import audit
from app.core.models import Permission, Role, RoleAssignment, RolePermission, User
from app.core.security import hash_password, password_problems
from app.core.service import bootstrap
from app.db import init_engine, session_factory


def create_admin(username: str, full_name: str, password: str | None) -> int:
    password = password or getpass.getpass("Password: ")
    problems = password_problems(password, get_settings().password_min_length, username)
    if problems:
        print("Password rejected:", "; ".join(problems))
        return 2
    with session_factory()() as db:
        bootstrap(db)
        if db.scalar(select(User).where(User.username == username)):
            print("User exists.")
            return 1
        role = db.scalar(select(Role).where(Role.key == "system_admin"))
        if role is None:
            keys = [k for k in db.scalars(select(Permission.key)) if k.startswith(("admin.", "audit.", "org.read",
                                                                                     "org.manage_types", "gis."))]
            role = Role(key="system_admin", name_ar="مسؤول النظام", name_en="System administrator", is_system=True,
                        require_mfa=True, permissions=[RolePermission(permission_key=k) for k in keys])
            db.add(role)
            db.flush()
        u = User(username=username, full_name=full_name, password_hash=hash_password(password))
        db.add(u)
        db.flush()
        db.add(RoleAssignment(user_id=u.id, role_id=role.id, reason="initial administrator"))
        audit.record(db, actor=None, action="system.create_admin", entity_type="user", entity_id=u.id,
                     summary=f"Initial administrator {username} created from CLI", sensitive=True)
        db.commit()
    print(f"Administrator '{username}' created. The role requires MFA: sign in and enable it under your profile.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin")
    ca.add_argument("--username", required=True)
    ca.add_argument("--full-name", required=True)
    ca.add_argument("--password", help="non-interactive (avoid on shared shells)")
    sub.add_parser("seed-demo")
    sub.add_parser("verify-audit")
    sub.add_parser("sync")
    rs = sub.add_parser("run-scheduler")
    rs.add_argument("--once", action="store_true", help="run one tick and exit")
    sub.add_parser("reindex-search")
    a = ap.parse_args(argv)
    init_engine()
    if a.cmd == "create-admin":
        return create_admin(a.username, a.full_name, a.password)
    if a.cmd == "seed-demo":
        from app.seed.demo import seed
        with session_factory()() as db:
            try:
                info = seed(db)
            except RuntimeError as e:
                print(e)
                return 1
        print(json.dumps(info, ensure_ascii=False, indent=2))
        print("DEMO users share the password above. Change or remove them before any real use.")
        return 0
    if a.cmd == "verify-audit":
        with session_factory()() as db:
            r = audit.verify_chain(db)
        print(json.dumps(r, indent=2))
        return 0 if r["valid"] else 3
    if a.cmd == "run-scheduler":
        from app import scheduler
        if a.once:
            print(json.dumps(scheduler.run_once()))
            return 0
        scheduler.loop()
        return 0
    if a.cmd == "reindex-search":
        from app.search.semantic import reindex
        with session_factory()() as db:
            print(json.dumps(reindex(db)))
        return 0
    if a.cmd == "sync":
        with session_factory()() as db:
            bootstrap(db)
        print("ok")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
