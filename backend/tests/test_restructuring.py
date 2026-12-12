"""Restructuring engine: structural changes must carry budgets, people, permissions and records with them."""

from decimal import Decimal

from sqlalchemy import func, select

from app.companies.models import Company
from app.core.models import RoleAssignment
from app.finance.models import BudgetLine
from app.hr.models import Employee, EmploymentHistory
from app.ops.models import ServiceRequest, ServiceType
from app.org.models import OrgUnit, OrgUnitHistory
from tests.conftest import unit_id


def totals(db):
    return {y: t for y, t in db.execute(select(BudgetLine.year, func.sum(BudgetLine.allocated - BudgetLine.transferred_out))
                                        .group_by(BudgetLine.year)).all()}


def staff(db, uid):
    return db.scalar(select(func.count()).select_from(Employee).where(Employee.unit_id == uid, Employee.status == "active"))


def plan(s, title, ops, justification="Testing the restructuring engine end to end."):
    r = s.post("/api/restructuring/plans", json={"title": title, "justification": justification, "operations": ops})
    assert r.status_code == 201, r.text
    return r.json()


def test_merge_full_lifecycle_moves_everything_and_preserves_totals(as_user, db):
    cln, wst = unit_id(db, "MUN-CLN"), unit_id(db, "MUN-WST")
    before_tot = totals(db)
    n_cln, n_wst = staff(db, cln), staff(db, wst)
    open_cln = db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.unit_id == cln, ServiceRequest.status.in_(("open", "in_progress"))))
    remaining = db.scalar(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out - BudgetLine.spent))
                          .where(BudgetLine.unit_id == cln, BudgetLine.status == "active"))

    author = as_user("orgdev")
    p = plan(author, "Merge street cleaning into waste management", [
        {"op_type": "merge_units", "params": {"source_ids": [cln], "target_id": wst}}])
    pv = author.post(f"/api/restructuring/plans/{p['id']}/preview").json()
    assert pv["ok"], pv
    assert pv["summary"]["employees_moved"] == n_cln
    assert Decimal(pv["summary"]["budget_amount_transferred"]) == remaining
    assert pv["invariants"]["budget_preserved"] and pv["invariants"]["employee_records_preserved"]
    assert pv["summary"]["records_reassigned"]["service_types"] == 2
    assert any("Duplicate leadership" in w for w in pv["warnings"])
    db.expire_all()
    assert staff(db, cln) == n_cln, "preview must not change data"

    assert author.post(f"/api/restructuring/plans/{p['id']}/submit").status_code == 200
    # separation of duties: author cannot approve
    assert author.post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "self"}).status_code == 403
    gov = as_user("governor")
    r = gov.post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Approved after review"})
    assert r.status_code == 200, r.text
    assert gov.post(f"/api/restructuring/plans/{p['id']}/execute").status_code == 403  # governor lacks execute
    r = author.post(f"/api/restructuring/plans/{p['id']}/execute")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "executed"

    db.expire_all()
    u = db.get(OrgUnit, cln)
    assert u.status == "archived" and u.successor_unit_id == wst
    assert staff(db, cln) == 0 and staff(db, wst) == n_cln + n_wst
    assert totals(db) == before_tot
    assert db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.unit_id == wst, ServiceRequest.status.in_(("open", "in_progress")))) >= open_cln
    assert db.scalar(select(func.count()).select_from(ServiceType).where(ServiceType.owning_unit_id == cln)) == 0
    assert db.scalar(select(func.count()).select_from(EmploymentHistory).where(
        EmploymentHistory.from_unit_id == cln)) == n_cln
    assert db.scalar(select(func.count()).select_from(BudgetLine).where(
        BudgetLine.unit_id == cln, BudgetLine.status == "active")) == 0
    assert db.scalar(select(func.count()).select_from(OrgUnitHistory).where(OrgUnitHistory.unit_id == cln,
                                                                            OrgUnitHistory.change_type == "archive")) == 1
    new_line = db.scalar(select(BudgetLine).where(BudgetLine.unit_id == wst, BudgetLine.source_line_id.is_not(None)))
    chain = author.get(f"/api/finance/lines/{new_line.id}/lineage").json()
    assert chain[0]["unit"] == "MUN-WST" and chain[1]["unit"] == "MUN-CLN"
    assert gov.get("/api/audit/verify").status_code == 403  # governor has no audit.read
    assert as_user("auditor").get("/api/audit/verify").json()["valid"] is True


def test_governor_can_self_approve_an_executive_plan(as_user, db):
    gov = as_user("governor")
    p = plan(gov, "Governor creates an executive unit", [{
        "op_type": "create_unit", "params": {
            "code": "GOV-TST", "name_ar": "وحدة اختبار", "name_en": "Test Unit",
            "type_key": "department", "admin_parent_id": unit_id(db, "GOV"),
        },
    }])
    assert gov.post(f"/api/restructuring/plans/{p['id']}/submit").status_code == 200
    approvals = gov.get("/api/dashboard/executive").json().get("approvals", [])
    assert any(x["type"] == "restructuring_plan" and x["id"] == p["id"] for x in approvals)
    r = gov.post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Governor approved own plan"})
    assert r.status_code == 200, r.text
    assert r.json()["approved_by"] == gov.get("/api/auth/me").json()["user"]["id"]


def test_split_preserves_budget_to_the_cent(as_user, db):
    rd = unit_id(db, "WRK-RD")
    before = totals(db)
    s = as_user("orgdev")
    p = plan(s, "Split roads into construction and maintenance", [{"op_type": "split_unit", "params": {
        "unit_id": rd, "new_units": [
            {"code": "WRK-RDC", "name_ar": "إنشاء الطرق", "name_en": "Road Construction", "share": 0.6},
            {"code": "WRK-RDM", "name_ar": "صيانة الطرق", "name_en": "Road Maintenance", "share": 0.4}],
        "default_part": "WRK-RDM"}}])
    pv = s.post(f"/api/restructuring/plans/{p['id']}/preview").json()
    assert pv["ok"], pv
    s.post(f"/api/restructuring/plans/{p['id']}/submit")
    as_user("governor").post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Approved"})
    assert s.post(f"/api/restructuring/plans/{p['id']}/execute").status_code == 200
    db.expire_all()
    assert totals(db) == before
    rdc = unit_id(db, "WRK-RDC")
    rdm = unit_id(db, "WRK-RDM")
    a = db.scalar(select(func.sum(BudgetLine.allocated)).where(BudgetLine.unit_id == rdc))
    b = db.scalar(select(func.sum(BudgetLine.allocated)).where(BudgetLine.unit_id == rdm))
    assert abs(float(a) / float(a + b) - 0.6) < 0.001
    assert staff(db, rd) == 0 and staff(db, rdm) > 0


def test_convert_to_company_transfers_staff_and_budget(as_user, db):
    cln = unit_id(db, "MUN-CLN")
    n = staff(db, cln)
    before = totals(db)
    s = as_user("orgdev")
    p = plan(s, "Corporatise street cleaning", [{"op_type": "convert_to_company", "params": {
        "unit_id": cln, "transfer_staff": True,
        "company": {"name_ar": "شركة نظافة الوادي", "name_en": "Valley Cleaning Co.", "ownership_pct": 100}}}])
    s.post(f"/api/restructuring/plans/{p['id']}/submit")
    as_user("governor").post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Approved"})
    r = s.post(f"/api/restructuring/plans/{p['id']}/execute")
    assert r.status_code == 200, r.text
    db.expire_all()
    c = db.scalar(select(Company).where(Company.origin_unit_id == cln))
    assert c and c.relationship == "wholly_owned"
    assert db.get(OrgUnit, cln).successor_company_id == c.id
    assert db.scalar(select(func.count()).select_from(Employee).where(Employee.employer_company_id == c.id,
                                                                      Employee.status == "transferred_out")) == n
    assert db.scalar(select(func.count()).select_from(BudgetLine).where(BudgetLine.company_id == c.id,
                                                                        BudgetLine.category == "company_subsidy")) > 0
    assert totals(db) == before
    assert db.scalar(select(func.count()).select_from(RoleAssignment).where(
        RoleAssignment.scope_unit_id == cln, RoleAssignment.revoked_at.is_(None))) == 0


def test_invalid_plans_are_refused_with_reasons(as_user, db):
    s = as_user("orgdev")
    gov, mun, court, wst = unit_id(db, "GOV"), unit_id(db, "MUN"), unit_id(db, "COURT"), unit_id(db, "MUN-WST")
    cases = [
        ([{"op_type": "move_unit", "params": {"unit_id": gov, "admin_parent_id": mun}}], "cycle"),
        ([{"op_type": "archive_unit", "params": {"unit_id": wst}}], "active employees"),
        ([{"op_type": "merge_units", "params": {"source_ids": [wst], "target_id": wst}}], "target cannot also be a source"),
        ([{"op_type": "create_unit", "params": {"code": "MUN", "name_ar": "x", "name_en": "x", "type_key": "department",
                                                "admin_parent_id": gov}}], "already used"),
    ]
    for ops, expected in cases:
        p = plan(s, "Invalid plan test", ops)
        pv = s.post(f"/api/restructuring/plans/{p['id']}/preview").json()
        assert not pv["ok"] and any(expected in m for m in pv["problems"]), (expected, pv)
        assert s.post(f"/api/restructuring/plans/{p['id']}/submit").status_code == 422
    # judiciary cannot be touched by executive plans (and orgdev has no coverage of the court anyway)
    r = s.post("/api/restructuring/plans", json={"title": "Move the court", "justification": "should never be allowed",
                                                 "operations": [{"op_type": "move_unit",
                                                                 "params": {"unit_id": court, "admin_parent_id": gov}}]})
    assert r.status_code == 403


def test_scope_limits_who_can_draft(as_user, db):
    works = as_user("works")  # minister scoped to Ministry of Public Works
    r = works.post("/api/restructuring/plans", json={"title": "Touch municipal services", "justification": "outside my scope",
                                                     "operations": [{"op_type": "rename_unit", "params": {
                                                         "unit_id": unit_id(db, "MUN-PRK"), "name_en": "x"}}]})
    assert r.status_code == 403
    r = works.post("/api/restructuring/plans", json={"title": "Rename lighting", "justification": "inside my own ministry",
                                                     "operations": [{"op_type": "rename_unit", "params": {
                                                         "unit_id": unit_id(db, "WRK-LGT"), "name_en": "Lighting & Energy"}}]})
    assert r.status_code == 201


def test_create_then_reference_new_unit_in_same_plan(as_user, db):
    s = as_user("orgdev")
    gov, plnurb = unit_id(db, "GOV"), unit_id(db, "PLN-URB")
    p = plan(s, "Independent urban planning authority", [
        {"op_type": "convert_to_authority", "params": {"unit_id": plnurb, "type_key": "authority"}},
        {"op_type": "create_unit", "params": {"code": "UPA-GIS", "name_ar": "وحدة البيانات المكانية",
                                              "name_en": "Spatial Data Unit", "type_key": "section",
                                              "admin_parent_id": plnurb}},
        {"op_type": "move_unit", "params": {"unit_id": "new:UPA-GIS", "financial_parent_id": gov}},
    ])
    pv = s.post(f"/api/restructuring/plans/{p['id']}/preview").json()
    assert pv["ok"], pv
    assert pv["summary"]["units_created"] == 1


def test_execution_failure_changes_nothing_and_is_recorded(as_user, db):
    s = as_user("orgdev")
    cln, wst = unit_id(db, "MUN-CLN"), unit_id(db, "MUN-WST")
    p = plan(s, "Merge that will go stale", [{"op_type": "merge_units", "params": {"source_ids": [cln], "target_id": wst}}])
    s.post(f"/api/restructuring/plans/{p['id']}/submit")
    as_user("governor").post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Approved"})
    # someone archives the target via another executed plan before this one runs
    p2 = plan(s, "Merge waste into parks first", [{"op_type": "merge_units", "params": {
        "source_ids": [wst], "target_id": unit_id(db, "MUN-PRK")}}])
    s.post(f"/api/restructuring/plans/{p2['id']}/submit")
    as_user("governor").post(f"/api/restructuring/plans/{p2['id']}/approve", json={"note": "Approved"})
    assert s.post(f"/api/restructuring/plans/{p2['id']}/execute").status_code == 200
    db.expire_all()
    n_before = staff(db, cln)
    r = s.post(f"/api/restructuring/plans/{p['id']}/execute")
    assert r.status_code == 422
    db.expire_all()
    assert staff(db, cln) == n_before
    assert s.get(f"/api/restructuring/plans/{p['id']}").json()["status"] == "failed"
