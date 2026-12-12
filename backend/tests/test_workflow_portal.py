"""Workflow engine and citizen portal: data-driven routing, fees, SoD, attachments, payments, separation of populations."""

import io
from decimal import Decimal

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from app.core.models import Notification
from app.workflow.engine import escalate_overdue
from app.workflow.models import Case, WorkflowDefinition
from tests.conftest import PASSWORD, unit_id
from tests.test_restructuring import plan

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class Citizen:
    def __init__(self, app, email=None, password=PASSWORD):
        self.c = TestClient(app, base_url="https://testserver")
        self.c.__enter__()
        if email:
            r = self.c.post("/api/portal/login", json={"email": email, "password": password})
            assert r.status_code == 200, r.text
            self.c.headers["X-CSRF-Token"] = r.json()["csrf_token"]

    def __getattr__(self, n):
        return getattr(self.c, n)


def defn(db, key):
    return db.scalar(select(WorkflowDefinition).where(WorkflowDefinition.key == key, WorkflowDefinition.status == "active"))


def test_citizen_and_staff_sessions_never_mix(app, as_user):
    cit = Citizen(app, "citizen1@demo.example")
    assert cit.get("/api/portal/me").status_code == 200
    assert cit.get("/api/auth/me").status_code == 401          # citizen cookie is not a staff session
    staff = as_user("agent")
    assert staff.get("/api/portal/me").status_code == 401        # and the reverse
    assert cit.post("/api/portal/requests", json={"type_id": 1, "description": "x" * 10},
                    headers={"X-CSRF-Token": "forged"}).status_code == 403
    new = Citizen(app)
    r = new.post("/api/portal/register", json={"email": "new.person@demo.example", "full_name": "New Person", "password": "short"})
    assert r.status_code == 422
    r = new.post("/api/portal/register", json={"email": "new.person@demo.example", "full_name": "New Person",
                                               "password": "A-much-better-passphrase-2026", "national_id": "1234567890"})
    assert r.status_code == 201 and r.json()["citizen"]["has_national_id"]


def test_building_permit_end_to_end(app, as_user, db):
    d = defn(db, "building_permit")
    cit = Citizen(app, "citizen1@demo.example")
    form = {"plot_no": "77/3", "area_m2": 500, "floors": 4, "usage": "commercial"}
    r = cit.post("/api/portal/cases", json={"definition_id": d.id, "form_data": form, "lat": 24.71, "lng": 46.67})
    assert r.status_code == 201, r.text
    case = r.json()
    assert Decimal(case["fees_total"]) == Decimal(500 + 2 * 500 + 1000)              # base + area + extra floors
    assert [s["key"] for s in case["route"]] == ["intake", "engineering", "planning", "final"]  # commercial adds planning
    cid = case["id"]
    assert cit.post(f"/api/portal/cases/{cid}/attachments", data={"kind": "site_plan"},
                    files={"file": ("plan.exe", b"MZ\x90\x00binary", "application/octet-stream")}).status_code == 415

    agent, engineer, planner, works = (as_user(u) for u in ("agent", "engineer", "planner", "works"))
    assert agent.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"}).status_code == 200
    # engineering requires the site plan
    r = engineer.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"})
    assert r.status_code == 422 and "site_plan" in r.text
    assert cit.post(f"/api/portal/cases/{cid}/attachments", data={"kind": "site_plan"},
                    files={"file": ("plan.png", PNG, "image/png")}).status_code == 201
    # separation of duties: the intake officer may not also do the engineering review
    assert agent.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"}).status_code in (403, 409)
    assert engineer.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"}).status_code == 200
    assert planner.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"}).status_code == 200
    # final approval blocked until fees are paid
    r = works.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"})
    assert r.status_code == 409 and "fees" in r.text
    paid = cit.post(f"/api/portal/cases/{cid}/pay").json()
    assert paid["payment"]["status"] == "paid" and paid["payment"]["provider"] == "simulated"
    r = works.post(f"/api/workflow/cases/{cid}/act", json={"action": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    mine = cit.get(f"/api/portal/cases/{cid}").json()
    assert mine["status"] == "approved" and "assigned_unit_id" not in mine          # citizens get no internals
    other = Citizen(app, "citizen2@demo.example")
    assert other.get(f"/api/portal/cases/{cid}").status_code == 404                  # nor anyone else's case


def test_return_and_resubmit_recomputes_route_and_fees(app, as_user, db):
    d = defn(db, "building_permit")
    cit = Citizen(app, "citizen1@demo.example")
    cid = cit.post("/api/portal/cases", json={"definition_id": d.id, "form_data": {
        "plot_no": "1/1", "area_m2": 300, "floors": 2, "usage": "commercial"}}).json()["id"]
    agent = as_user("agent")
    assert agent.post(f"/api/workflow/cases/{cid}/act", json={"action": "return", "note": "x"}).status_code == 422  # reason needed
    assert agent.post(f"/api/workflow/cases/{cid}/act", json={"action": "return", "note": "Wrong plot number"}).status_code == 200
    r = cit.post(f"/api/portal/cases/{cid}/resubmit", json={"form_data": {"plot_no": "1/2", "area_m2": 300, "floors": 2,
                                                                           "usage": "residential"}})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_review" and "planning" not in [s["key"] for s in r.json()["route"]]
    assert Decimal(r.json()["fees_total"]) == Decimal(1100)


def test_overdue_cases_escalate_to_heads(db, app):
    c = db.scalar(select(Case).where(Case.status.in_(("submitted", "in_review"))).order_by(Case.id).limit(1))
    from datetime import timedelta

    from app.db import utcnow
    c.stage_due_at, c.escalation_level = utcnow() - timedelta(days=40), 0
    db.commit()
    before = db.scalar(select(func.count()).select_from(Notification))
    assert escalate_overdue(db) >= 1
    db.commit()
    db.refresh(c)
    assert c.escalation_level >= 1
    assert db.scalar(select(func.count()).select_from(Notification)) > before


def test_designer_validates_versions_and_protects_running_cases(as_user, db):
    admin = as_user("admin")
    body = {"key": "tree_cutting", "name_ar": "تصريح إزالة شجرة", "name_en": "Tree removal permit", "category": "permit",
            "owning_unit_id": unit_id(db, "MUN"), "form_schema": [{"key": "trees", "type": "number", "required": True}],
            "stages": [{"key": "court", "name_en": "Court", "unit_id": unit_id(db, "COURT"), "sla_days": 3, "actions": ["approve"]}]}
    did = admin.post("/api/workflow/definitions", json=body).json()["id"]
    r = admin.post(f"/api/workflow/definitions/{did}/publish")
    assert r.status_code == 422 and "court" in r.text                       # workflows cannot route through a court
    body["stages"] = [{"key": "parks", "name_en": "Parks", "unit_id": unit_id(db, "MUN-PRK"), "sla_days": 3, "actions": ["approve", "reject"]}]
    assert admin.put(f"/api/workflow/definitions/{did}", json=body).status_code == 200
    assert admin.post(f"/api/workflow/definitions/{did}/publish").json()["status"] == "active"
    agent = as_user("municipal")
    cid = agent.post("/api/workflow/cases", json={"definition_id": did, "applicant_name": "Test Applicant",
                                                    "form_data": {"trees": 2}}).json()["id"]
    v2 = admin.post(f"/api/workflow/definitions/{did}/new-version").json()
    body["stages"][0]["sla_days"] = 10
    admin.put(f"/api/workflow/definitions/{v2['id']}", json=body)
    admin.post(f"/api/workflow/definitions/{v2['id']}/publish")
    db.expire_all()
    assert db.get(WorkflowDefinition, did).status == "retired"
    assert db.get(Case, cid).snapshot["stages"][0]["sla_days"] == 3          # the running case keeps its rules


def test_restructuring_reroutes_workflows_and_rehomes_commitments(as_user, db):
    from app.finance.models import BudgetLine
    from app.procurement.models import Commitment, Contract
    wst, cln = unit_id(db, "MUN-WST"), unit_id(db, "MUN-CLN")
    d = defn(db, "shop_license")
    stages = [dict(s) for s in d.stages]
    stages[0]["unit_id"] = wst            # route a stage through the unit that will disappear
    d.stages = stages
    db.commit()
    open_com = db.scalar(select(func.sum(Commitment.open_amount)).join(BudgetLine, BudgetLine.id == Commitment.budget_line_id)
                         .where(BudgetLine.unit_id == wst, Commitment.status == "open"))
    assert open_com and open_com > 0
    author = as_user("orgdev")
    p = plan(author, "Merge waste into cleaning", [{"op_type": "merge_units", "params": {"source_ids": [wst], "target_id": cln}}])
    pv = author.post(f"/api/restructuring/plans/{p['id']}/preview").json()
    assert pv["ok"], pv
    assert pv["summary"]["records_reassigned"].get("workflow_stages") == 1
    assert pv["summary"]["records_reassigned"].get("commitments_rehomed", 0) >= 1
    author.post(f"/api/restructuring/plans/{p['id']}/submit")
    as_user("governor").post(f"/api/restructuring/plans/{p['id']}/approve", json={"note": "Approved after review"})
    assert author.post(f"/api/restructuring/plans/{p['id']}/execute").status_code == 200
    db.expire_all()
    assert all(s["unit_id"] != wst for s in db.get(WorkflowDefinition, d.id).stages)
    assert not db.scalar(select(func.count()).select_from(Contract).where(Contract.unit_id == wst, Contract.status == "active"))
    moved = db.scalar(select(func.sum(Commitment.open_amount)).join(BudgetLine, BudgetLine.id == Commitment.budget_line_id)
                      .where(BudgetLine.unit_id == cln, BudgetLine.status == "active", Commitment.status == "open"))
    assert moved >= open_com


def test_appointments_capacity_and_ownership(app):
    cit, other = Citizen(app, "citizen1@demo.example"), Citizen(app, "citizen3@demo.example")
    slot = next(s for s in cit.get("/api/portal/slots").json() if s["free"] == 2)
    assert cit.post("/api/portal/appointments", json={"slot_id": slot["id"]}).status_code == 201
    assert cit.post("/api/portal/appointments", json={"slot_id": slot["id"]}).status_code == 409   # no double booking
    assert other.post("/api/portal/appointments", json={"slot_id": slot["id"]}).status_code == 201
    third = Citizen(app, "citizen2@demo.example")
    assert third.post("/api/portal/appointments", json={"slot_id": slot["id"]}).status_code == 409  # full
    mine = cit.get("/api/portal/appointments").json()
    assert other.post(f"/api/portal/appointments/{mine[0]['id']}/cancel").status_code == 404


def test_attachment_images_are_type_checked_not_trusted_by_name(app):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG")
    from app.core.files import sniff
    assert sniff(buf.getvalue()) == "image/jpeg"
    assert sniff(b"<html>") is None
