"""Judicial independence, oversight powers, anonymous integrity reports, place-based public safety, legislation."""

import pytest
from sqlalchemy import select, text

from app.core.models import AuditEvent, Role, RoleAssignment, RolePermission, User
from app.judiciary.models import CourtCase, Judgment
from app.ops.models import Violation
from app.oversight.models import IntegrityReport
from tests.conftest import unit_id
from tests.test_workflow_portal import Citizen


def test_executive_never_reaches_court_records_even_with_the_permission(as_user, db):
    gov = as_user("governor")
    assert gov.get("/api/judiciary/cases").status_code == 403
    stats = gov.get("/api/judiciary/stats").json()
    assert stats["pending"] >= 1 and "title" not in str(stats["by_kind"])          # aggregate only
    # even a government-wide executive grant of judiciary.read must not reach a judicial unit
    role = Role(key="exec_court_reader", name_ar="x", name_en="x", domain="executive",
                permissions=[RolePermission(permission_key="judiciary.read")])
    db.add(role)
    db.flush()
    from app.db import utcnow
    db.add(RoleAssignment(user_id=db.scalar(select(User.id).where(User.username == "governor")), role_id=role.id,
                          valid_from=utcnow(), reason="test"))
    db.commit()
    gov = as_user("governor")
    assert gov.get("/api/judiciary/cases").json() == []
    cid = db.scalar(select(CourtCase.id).limit(1))
    assert gov.get(f"/api/judiciary/cases/{cid}").status_code == 403
    assert len(as_user("judge").get("/api/judiciary/cases").json()) >= 5


def test_appeal_suspends_collection_and_only_the_court_decides(app, as_user, db):
    c1 = Citizen(app, "citizen1@demo.example")
    vs = c1.get("/api/portal/violations").json()
    v = next(x for x in vs if x["appeal_status"] == "none" and not x["fine_paid"])
    r = c1.post(f"/api/portal/violations/{v['id']}/appeal", json={"grounds": "The vehicle was not mine on that date; I was abroad."})
    assert r.status_code == 201
    assert c1.post(f"/api/portal/violations/{v['id']}/pay").status_code == 409        # collection suspended
    case = db.scalar(select(CourtCase).where(CourtCase.violation_id == v["id"]))
    judge, clerk = as_user("judge"), as_user("clerk")
    assert clerk.post(f"/api/judiciary/cases/{case.id}/judgment", json={"outcome": "cancelled", "summary": "Fine cancelled.",
                                                                        "text": "The respondent did not prove the violation."}).status_code == 403
    r = judge.post(f"/api/judiciary/cases/{case.id}/judgment", json={"outcome": "cancelled", "summary": "Fine cancelled.",
                                                                     "text": "The respondent did not prove the violation."})
    assert r.status_code == 201, r.text
    db.expire_all()
    vio = db.get(Violation, v["id"])
    assert vio.appeal_status == "cancelled" and vio.status == "dismissed"
    assert c1.post(f"/api/portal/violations/{v['id']}/pay").status_code == 409
    assert judge.post(f"/api/judiciary/cases/{case.id}/judgment", json={"outcome": "upheld", "summary": "Second attempt", "text": "x" * 30}).status_code == 409
    with pytest.raises(Exception, match="immutable"):
        db.execute(text("UPDATE judgments SET outcome = 'upheld' WHERE case_id = :c"), {"c": case.id})
    db.rollback()
    assert db.scalar(select(Judgment.outcome).where(Judgment.case_id == case.id)) == "cancelled"
    assert judge.post(f"/api/judiciary/cases/{case.id}/judgment/corrections", json={"text": "Clerical correction of the date."}).status_code == 201


def test_findings_are_closed_only_by_oversight(as_user, db):
    aud, works, gov = as_user("auditor"), as_user("works"), as_user("governor")
    r = aud.post("/api/oversight/findings", json={"oversight_unit_id": unit_id(db, "AUDIT"), "subject_unit_id": unit_id(db, "WRK-RD"),
                                                  "title": "Unverified quantities", "description": "Asphalt quantities not verified.",
                                                  "recommendation": "Introduce independent quantity surveys.", "severity": 3})
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert works.post(f"/api/oversight/findings/{fid}/respond", json={"text": "Accepted; survey team appointed.", "progress": 20}).status_code == 200
    assert works.post(f"/api/oversight/findings/{fid}/decide", json={"action": "close", "note": "done"}).status_code == 403
    assert gov.post(f"/api/oversight/findings/{fid}/decide", json={"action": "close", "note": "done"}).status_code == 403
    assert as_user("municipal").get(f"/api/oversight/findings/{fid}").status_code == 404   # other ministry can't see it
    assert aud.post(f"/api/oversight/findings/{fid}/decide", json={"action": "close", "note": "Verified on site"}).json()["status"] == "closed"


def test_anonymous_integrity_reports(app, as_user, db):
    from fastapi.testclient import TestClient
    anon = TestClient(app, base_url="https://testserver")
    r = anon.post("/api/public/integrity", json={"category": "bribery", "description": "A payment was requested to speed up a permit file."})
    assert r.status_code == 201
    code = r.json()["tracking_code"]
    assert anon.get(f"/api/public/integrity/{code}").json()["status"] == "received"
    assert anon.get("/api/public/integrity/DEMO-TRACK-2026").json()["status"] == "assessing"
    rep = db.scalar(select(IntegrityReport).where(IntegrityReport.ref == r.json()["ref"]))
    assert code not in (rep.tracking_hash, rep.description)
    ev = db.scalar(select(AuditEvent).where(AuditEvent.action == "integrity.received", AuditEvent.entity_id == str(rep.id)))
    assert ev.ip is None and ev.actor_id is None
    assert as_user("governor").get("/api/oversight/integrity-reports").status_code == 403
    assert any(x["id"] == rep.id for x in as_user("auditor").get("/api/oversight/integrity-reports").json())


def test_public_safety_is_place_based_only(as_user):
    pol = as_user("police")
    base = {"category": "theft", "lat": 24.71234, "lng": 46.67891, "occurred_at": "2026-11-01T20:00:00Z"}
    r = pol.post("/api/police/reports", json={**base, "summary": "Suspect phone 0551234567 seen"})
    assert r.status_code == 422 and "personal data" in r.text
    r = pol.post("/api/police/reports", json={**base, "summary": "Bicycle taken from a rack near the park"})
    assert r.status_code == 201
    lat, lng = r.json()["snapped_to"]
    assert round(lat / 0.0025, 6) == round(lat / 0.0025) and (lat, lng) != (24.71234, 46.67891)
    grid = pol.get("/api/police/grid").json()
    assert grid["features"] and all(f["properties"]["reports"] >= grid["k_min"] for f in grid["features"])
    assert as_user("works").get("/api/police/stats").status_code == 403
    assert as_user("governor").get("/api/police/stats").status_code == 200


def test_regulations_drafted_by_executive_enacted_by_council(as_user, app):
    planner, council = as_user("planner"), as_user("council")
    r = planner.post("/api/judiciary/regulations", json={"title_ar": "لائحة المقاهي", "title_en": "Cafes by-law",
                                                         "body": "Article 1: cafes must close by 2am in residential areas."})
    rid = r.json()["id"]
    assert planner.post(f"/api/judiciary/regulations/{rid}/stage", json={"action": "submit"}).status_code == 200
    assert planner.post(f"/api/judiciary/regulations/{rid}/stage", json={"action": "enact"}).status_code == 403
    assert council.post(f"/api/judiciary/regulations/{rid}/stage", json={"action": "enact"}).status_code == 422
    assert council.post(f"/api/judiciary/regulations/{rid}/stage", json={
        "action": "enact", "note": "Minutes M-18; 7 for, 1 against"}).json()["status"] == "enacted"
    from fastapi.testclient import TestClient
    pub = TestClient(app, base_url="https://testserver").get("/api/public/regulations").json()
    assert any(x["id"] == rid for x in pub) and all("drafted_by" not in x for x in pub)
