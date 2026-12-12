"""Authorization: RBAC (roles → permissions) + ABAC (org scope, district scope, validity window, MFA, domain).

Decision rule: a permission is granted on a resource if at least one *effective* assignment
  * carries the permission,
  * is inside its validity window and not revoked,
  * satisfies MFA if its role requires MFA,
  * covers the resource's org unit (scope unit, optionally with descendants), and
  * covers the resource's district (if the assignment is geographically limited).

Independent bodies: a unit under an `oversight` or `judicial` unit (inclusive) is *protected*. Executive
assignments never reach it through a wider scope (not even government-wide); only an assignment scoped
inside that protected subtree, or a role whose domain matches the protection kind, covers it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.models import Role, RoleAssignment, User
from app.db import utcnow
from app.org.models import OrgUnit


class OrgIndex:
    """In-memory view of the administrative tree (units are few: hundreds to low thousands)."""

    def __init__(self, rows: list[tuple[int, int | None, str, str]]) -> None:
        self.parent: dict[int, int | None] = {}
        self.independence: dict[int, str] = {}
        self.status: dict[int, str] = {}
        self.children: dict[int | None, list[int]] = defaultdict(list)
        for uid, parent, independence, status in rows:
            self.parent[uid] = parent
            self.independence[uid] = independence
            self.status[uid] = status
            self.children[parent].append(uid)

    @classmethod
    def load(cls, db: Session) -> OrgIndex:
        return cls(db.execute(select(OrgUnit.id, OrgUnit.admin_parent_id, OrgUnit.independence, OrgUnit.status)).all())

    def ancestors(self, uid: int) -> list[int]:
        out, seen = [], set()
        cur = self.parent.get(uid)
        while cur is not None and cur not in seen:
            out.append(cur)
            seen.add(cur)
            cur = self.parent.get(cur)
        return out

    def descendants(self, uid: int) -> set[int]:
        out, stack = set(), [uid]
        while stack:
            for c in self.children.get(stack.pop(), []):
                if c not in out:
                    out.add(c)
                    stack.append(c)
        return out

    def protection(self, uid: int) -> tuple[str, int] | None:
        """(kind, protected_root) if the unit sits in an independent subtree."""
        for u in [uid, *self.ancestors(uid)]:
            kind = self.independence.get(u, "none")
            if kind != "none":
                return kind, u
        return None

    def all_ids(self) -> set[int]:
        return set(self.parent)


@dataclass
class Grant:
    assignment_id: int
    role_key: str
    domain: str
    permissions: frozenset[str]
    scope_unit_id: int | None
    include_descendants: bool
    scope_district_id: int | None
    valid_until: datetime | None
    delegated: bool


@dataclass
class Principal:
    user: User
    grants: list[Grant]
    db: Session
    session_id: int | None = None
    mfa_passed: bool = False
    ip: str | None = None
    _org: OrgIndex | None = field(default=None, repr=False)

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def full_name(self) -> str:
        return self.user.full_name

    @property
    def org(self) -> OrgIndex:
        if self._org is None:
            self._org = OrgIndex.load(self.db)
        return self._org

    @cached_property
    def permissions(self) -> set[str]:
        return {p for g in self.grants for p in g.permissions}

    def has_any(self, perm: str) -> bool:
        return perm in self.permissions

    def has_direct_role(self, role_key: str) -> bool:
        return any(g.role_key == role_key and not g.delegated for g in self.grants)

    def _covers_unit(self, g: Grant, unit_id: int) -> bool:
        org = self.org
        if g.scope_unit_id is None or g.scope_unit_id == unit_id:
            in_scope = True
        else:
            in_scope = g.include_descendants and g.scope_unit_id in org.ancestors(unit_id)
        if not in_scope:
            return False
        prot = org.protection(unit_id)
        if prot is None:
            return True
        kind, root = prot
        if g.domain == kind:
            return True
        # executive grant: only if the grant itself is anchored inside the protected subtree
        return g.scope_unit_id is not None and (g.scope_unit_id == root or root in org.ancestors(g.scope_unit_id))

    def can(self, perm: str, unit_id: int | None = None, district_id: int | None = None) -> bool:
        for g in self.grants:
            if perm not in g.permissions:
                continue
            if unit_id is not None and not self._covers_unit(g, unit_id):
                continue
            if unit_id is None and g.scope_unit_id is not None:
                # resource not tied to a unit: only unit-unrestricted grants qualify
                continue
            if g.scope_district_id is not None and district_id is not None and g.scope_district_id != district_id:
                continue
            if g.scope_district_id is not None and district_id is None and unit_id is None:
                continue
            return True
        return False

    def unit_scope(self, perm: str) -> set[int]:
        """All unit ids on which `perm` is granted (for filtering lists)."""
        out: set[int] = set()
        for uid in self.org.all_ids():
            if any(perm in g.permissions and self._covers_unit(g, uid) for g in self.grants):
                out.add(uid)
        return out

    def district_scope(self, perm: str) -> set[int] | None:
        """None = all districts; otherwise the districts the user is limited to."""
        ds: set[int] = set()
        for g in self.grants:
            if perm in g.permissions:
                if g.scope_district_id is None:
                    return None
                ds.add(g.scope_district_id)
        return ds

    def has_global(self, perm: str) -> bool:
        return any(perm in g.permissions and g.scope_unit_id is None and g.scope_district_id is None
                   for g in self.grants)


def effective_assignments(db: Session, user_id: int, at: datetime | None = None) -> list[RoleAssignment]:
    at = at or utcnow()
    rows = db.scalars(
        select(RoleAssignment).options(selectinload(RoleAssignment.role).selectinload(Role.permissions))
        .where(RoleAssignment.user_id == user_id, RoleAssignment.revoked_at.is_(None),
               RoleAssignment.valid_from <= at)
    ).all()
    active = [a for a in rows if a.valid_until is None or at < a.valid_until]
    # A delegation is only as alive as the assignment it was delegated from.
    by_id = {a.id: a for a in active}
    result = []
    for a in active:
        if a.delegated_from_id is not None:
            src = by_id.get(a.delegated_from_id) or db.get(RoleAssignment, a.delegated_from_id)
            if src is None or not src.active_at(at):
                continue
        result.append(a)
    return result


def build_principal(db: Session, user: User, *, mfa_passed: bool, session_id: int | None = None,
                    ip: str | None = None) -> Principal:
    grants = []
    for a in effective_assignments(db, user.id):
        if a.role.require_mfa and not mfa_passed:
            continue
        grants.append(Grant(
            assignment_id=a.id, role_key=a.role.key, domain=a.role.domain,
            permissions=frozenset(a.role.permission_keys), scope_unit_id=a.scope_unit_id,
            include_descendants=a.include_descendants, scope_district_id=a.scope_district_id,
            valid_until=a.valid_until, delegated=a.delegated_from_id is not None))
    return Principal(user=user, grants=grants, db=db, session_id=session_id, mfa_passed=mfa_passed, ip=ip)
