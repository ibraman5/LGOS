"""Exports, scheduled reports, AI-assisted suggestions (no training), unified and semantic search."""

import io
import json

from openpyxl import load_workbook
from PIL import Image
from sqlalchemy import select

from app.advisor.providers import LLMResponse, Scripted, set_provider_override
from app.analytics.service import sanitize_image
from app.core.models import RoleAssignment, User
from app.db import utcnow
from app.reports.api import run_schedule
from app.reports.models import GeneratedReport, ReportSchedule
from tests.conftest import unit_id


def test_exports_are_real_files_and_scoped(as_user, db):
    fin, works = as_user("finance"), as_user("works")
    x = fin.get("/api/reports/budget_execution/export", params={"fmt": "xlsx", "locale": "ar"})
    assert x.status_code == 200 and x.content[:2] == b"PK"
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws.sheet_view.rightToLeft and ws.max_row > 20
    pdf = fin.get("/api/reports/budget_execution/export", params={"fmt": "pdf", "locale": "ar"})
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and len(pdf.content) > 5000
    csv = fin.get("/api/reports/projects_status/export", params={"fmt": "csv", "locale": "en"})
    assert csv.status_code in (200, 403)
    rows = works.get("/api/reports/budget_execution/data").json()["rows"]
    names = {r["unit_en"] for r in rows}
    assert names and all("Works" in n or n in ("Roads Department", "Public Lighting Department", "Building Permits Department")
                         for n in names)
    keys = {r["key"] for r in as_user("judge").get("/api/reports").json()} if as_user("judge").get("/api/reports").status_code == 200 else set()
    assert "budget_execution" not in keys


def test_schedule_runs_as_owner_and_stops_when_access_is_revoked(db):
    s = db.scalar(select(ReportSchedule).limit(1))
    g = run_schedule(db, s)
    db.commit()
    assert g and db.get(GeneratedReport, g.id).size > 1000
    owner = db.scalar(select(User).where(User.id == s.owner_id))
    for a in db.scalars(select(RoleAssignment).where(RoleAssignment.user_id == owner.id)):
        a.revoked_at = utcnow()
    db.commit()
    assert run_schedule(db, s) is None
    db.commit()
    assert s.active is False and "no longer has access" in s.last_error


def test_request_classification_rules_and_model(as_user):
    agent = as_user("agent")
    r = agent.post("/api/analytics/classify-request", json={"text": "حفرة كبيرة في الشارع أمام المدرسة وخطر على السيارات"}).json()
    assert r["engine"] == "rules" and r["output"]["type"]["key"] == "pothole" and r["output"]["priority"] == "high"
    set_provider_override(Scripted([LLMResponse(text=json.dumps({"type_key": "street_light", "priority": "medium",
                                                                 "confidence": 0.82, "reason": "lighting"}))]))
    try:
        r = agent.post("/api/analytics/classify-request", json={"text": "The lamp post on our street is dark"}).json()
    finally:
        set_provider_override(None)
    assert r["engine"].startswith("llm:") and r["output"]["type"]["key"] == "street_light"
    q = agent.get("/api/analytics/quality").json()
    assert any(x["engine"] == "rules" and x["acceptance_rate"] for x in q)


def test_photo_analysis_strips_metadata_and_needs_a_model(as_user, db):
    buf = io.BytesIO()
    img = Image.new("RGB", (2000, 1500), (120, 90, 60))
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"
    img.save(buf, "JPEG", exif=exif)
    clean = sanitize_image(buf.getvalue())
    out = Image.open(io.BytesIO(clean))
    assert max(out.size) == 1024 and not out.getexif()
    agent = as_user("agent")
    files = {"file": ("p.jpg", buf.getvalue(), "image/jpeg")}
    assert agent.post("/api/analytics/photo", files=files).status_code == 503
    sc = Scripted([LLMResponse(text='{"kind": "illegal_dumping", "confidence": 0.7, "description": "Rubble on empty land", "severity": 2}')])
    set_provider_override(sc)
    try:
        r = agent.post("/api/analytics/photo", files={"file": ("p.jpg", buf.getvalue(), "image/jpeg")})
    finally:
        set_provider_override(None)
    assert r.status_code == 200 and r.json()["output"]["kind"] == "illegal_dumping"
    sent = sc.seen[0]["messages"][0]["content"]
    assert any(part.get("type") == "image_url" for part in sent) and "Do NOT identify" in sent[0]["text"]
    sid = r.json()["id"]
    r = agent.post(f"/api/analytics/suggestions/{sid}/accept-violation", json={
        "kind": "illegal_dumping", "unit_id": unit_id(db, "WRK-BLD"), "lat": 24.7, "lng": 46.7, "description": "Confirmed on site"})
    assert r.status_code == 201


def test_unified_and_semantic_search_respect_permissions(as_user, db):
    import pytest

    from app.search.semantic import available
    if not available(db):
        pytest.skip("pgvector not installed in this database")
    gov = as_user("governor")
    r = gov.get("/api/search", params={"q": "صيانة"}).json()
    kinds = {g["kind"] for g in r["groups"]}
    assert {"contracts"} & kinds and r["related"]["mode"] in ("lexical", "semantic")
    sem = gov.get("/api/search/semantic", params={"q": "دمج إدارتين لم يحسن الخدمة"}).json()
    assert sem["results"] and sem["results"][0]["entity_type"] in ("lesson", "decision")
    pol = as_user("police")   # no memory.read
    sem = pol.get("/api/search/semantic", params={"q": "دمج إدارتين لم يحسن الخدمة"}).json()
    assert all(x["entity_type"] in ("regulation",) for x in sem["results"])
    works = as_user("works")
    emp = works.get("/api/search", params={"q": "E10"}).json()
    hr_group = next((g for g in emp["groups"] if g["kind"] == "employees"), None)
    assert hr_group is None or all(i["link"].startswith("/hr") for i in hr_group["items"])
