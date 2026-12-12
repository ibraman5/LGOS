"""RBAC + ABAC: org scope, independence of judicial/oversight bodies, sensitive data, delegation, modules."""

from datetime import timedelta

from sqlalchemy import select

from app.core.models import User
from app.db import utcnow
from tests.conftest import unit_id


def test_scoped_minister_sees_only_own_ministry(as_user, db):
    works = as_user("works")
    units = works.get("/api/org/units").json()
    codes = {u["code"] for u in units}
    assert codes == {"WRK", "WRK-RD", "WRK-LGT", "WRK-BLD"}
    assert works.get(f"/api/org/units/{unit_id(db, 'FIN')}").status_code == 403
    assert {p["unit_id"] for p in works.get("/api/projects").json()} <= {unit_id(db, c) for c in codes}
    assert works.get("/api/companies").status_code == 403  # no companies.read


def test_independent_bodies_are_not_covered_by_executive_global_scope(as_user, db):
    gov = as_user("governor")
    court, audit_c = unit_id(db, "COURT"), unit_id(db, "AUDIT")
    assert gov.get(f"/api/org/units/{court}").status_code == 403
    assert gov.get(f"/api/org/units/{audit_c}").status_code == 403
    listed = {u["code"]: u for u in gov.get("/api/org/units").json()}
    assert listed["COURT"]["restricted"] is True and "employees" not in listed["COURT"]
    assert as_user("judge").get(f"/api/org/units/{court}").status_code == 200
    assert as_user("auditor").get(f"/api/org/units/{audit_c}").status_code == 200


def test_salaries_only_with_sensitive_permission(as_user, db):
    rd = unit_id(db, "WRK-RD")
    rows = as_user("works").get("/api/hr/employees", params={"unit_id": rd}).json()
    assert rows and all(r["monthly_salary"] is None for r in rows)
    rows = as_user("finance").get("/api/hr/employees", params={"unit_id": rd}).json()
    assert all(r["monthly_salary"] is not None for r in rows)


def test_delegation_is_time_and_scope_bounded(as_user, db):
    works = as_user("works")
    me = works.get("/api/auth/me").json()
    src = next(g for g in me["grants"] if g["role"] == "minister")
    planner_id = db.scalar(select(User.id).where(User.username == "planner"))
    until = (utcnow() + timedelta(days=7)).isoformat()
    # outside original scope
    r = works.post("/api/delegations", json={"from_assignment_id": src["assignment_id"], "to_user_id": planner_id,
                                             "valid_until": until, "scope_unit_id": unit_id(db, "MUN"),
                                             "reason": "cover leave"})
    assert r.status_code == 409
    r = works.post("/api/delegations", json={"from_assignment_id": src["assignment_id"], "to_user_id": planner_id,
                                             "valid_until": until, "scope_unit_id": unit_id(db, "WRK-RD"),
                                             "reason": "Annual leave cover"})
    assert r.status_code == 201, r.text
    deleg_id = r.json()["id"]
    planner = as_user("planner")
    assert "projects.manage" in planner.get("/api/auth/me").json()["permissions"]
    # delegate cannot delegate again
    assert planner.post("/api/delegations", json={"from_assignment_id": deleg_id, "to_user_id": 1,
                                                  "valid_until": until, "reason": "chain"}).status_code in (403, 409)
    # revoking the source kills the delegation
    admin = as_user("admin")
    assert admin.post(f"/api/admin/assignments/{src['assignment_id']}/revoke",
                      params={"reason": "end of term"}).status_code == 200
    assert "projects.manage" not in as_user("planner").get("/api/auth/me").json()["permissions"]


def test_custom_role_creation(as_user, db):
    admin = as_user("admin")
    r = admin.post("/api/admin/roles", json={"key": "district_supervisor", "name_ar": "مشرف حي",
                                             "name_en": "District supervisor",
                                             "permissions": ["ops.read", "services.read"]})
    assert r.status_code == 201
    assert admin.post("/api/admin/roles", json={"key": "bad", "name_ar": "x", "name_en": "x",
                                                "permissions": ["does.not.exist"]}).status_code == 422
    # district-scoped assignment limits the map layer to that district
    planner_id = db.scalar(select(User.id).where(User.username == "council"))
    from app.ops.models import District
    d1 = db.scalar(select(District.id).where(District.code == "D01"))
    a = admin.post("/api/admin/assignments", json={"user_id": planner_id, "role_id": r.json()["id"],
                                                   "scope_district_id": d1, "reason": "district pilot"})
    assert a.status_code == 201


def test_module_registry_dependencies_and_open_items(as_user):
    admin = as_user("admin")
    r = admin.put("/api/admin/modules/services", json={"enabled": False})
    assert r.status_code == 409
    blockers = r.json()["detail"]["blockers"]
    assert {"ops", "simulator"} <= set(blockers[0]["modules"])
    r = admin.put("/api/admin/modules/ops", json={"enabled": False})
    assert r.status_code == 409 and any(b["type"] == "open_items" for b in r.json()["detail"]["blockers"])
    assert admin.put("/api/admin/modules/core", json={"enabled": False}).status_code == 409
    # optional modules ship now; judiciary cannot be switched off while cases are pending
    r = admin.put("/api/admin/modules/judiciary", json={"enabled": False})
    assert r.status_code == 409 and any(b["type"] == "open_items" for b in r.json()["detail"]["blockers"])
    assert admin.put("/api/admin/modules/advisor", json={"enabled": False, "justification": "pilot pause"}).status_code == 200
    gov = as_user("governor")
    assert gov.get("/api/advisor/status").status_code == 404
    assert "advisor" not in gov.get("/api/auth/me").json()["modules"]
    assert admin.put("/api/admin/modules/advisor", json={"enabled": True}).status_code == 200
    assert gov.get("/api/advisor/status").status_code == 200


def test_government_profile_is_configurable(as_user):
    admin = as_user("admin")
    r = admin.put("/api/settings/profile", json={"name_ar": "بلدية صغيرة", "name_en": "Small Municipality",
                                                 "gov_type": "municipality", "level": "local",
                                                 "jurisdictions": ["municipal_services"]})
    assert r.status_code == 200 and r.json()["gov_type"] == "municipality"
    assert admin.post("/api/settings/unit-types", json={"key": "district_office", "name_ar": "مكتب حي",
                                                        "name_en": "District office", "rank": 60}).status_code == 201
    assert as_user("works").put("/api/settings/profile", json={"name_ar": "x", "name_en": "x", "gov_type": "x",
                                                               "level": "x"}).status_code == 403
