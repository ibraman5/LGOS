"""Policy simulator, institutional memory, operations center and command center."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app.hr.models import Employee
from app.ops.models import ServiceRequest
from tests.conftest import unit_id


# ---------------------------------------------------------------- simulator
def test_merge_simulation_uses_real_data_and_three_levels(as_user, db):
    s = as_user("governor")
    wrk, trn = unit_id(db, "WRK"), unit_id(db, "TRN")
    r = s.post("/api/simulator/run", json={"kind": "merge", "inputs": {"unit_ids": [wrk, trn], "target_id": wrk}})
    assert r.status_code == 200, r.text
    out = r.json()
    lv = out["financial"]
    assert lv["conservative"]["net_3_years"] <= lv["base"]["net_3_years"] <= lv["optimistic"]["net_3_years"]
    per = {u["code"]: u for u in out["administrative"]["per_unit"]}
    from app.core.authz import OrgIndex
    fam = {wrk} | OrgIndex.load(db).descendants(wrk)
    payroll = db.scalar(select(func.sum(Employee.monthly_salary)).where(Employee.unit_id.in_(fam),
                                                                        Employee.status == "active"))
    assert per["WRK"]["annual_payroll"] == round(float(payroll) * 12)
    assert out["sources"] and out["assumptions"] and out["headline"]["ar"] and out["risks"]
    assert out["plan_template"]["op_type"] == "merge_units"


def test_assumption_override_changes_result(as_user, db):
    s = as_user("governor")
    inputs = {"unit_ids": [unit_id(db, "WRK"), unit_id(db, "TRN")]}
    a = s.post("/api/simulator/run", json={"kind": "merge", "inputs": inputs}).json()
    b = s.post("/api/simulator/run", json={"kind": "merge", "inputs": inputs,
                                           "assumptions": {"support_synergy_rate": 0.2}}).json()
    assert b["financial"]["base"]["support_synergies"] > a["financial"]["base"]["support_synergies"]
    assert any(x.get("overridden") for x in b["assumptions"])


def test_corporatize_budget_cut_and_new_unit(as_user, db):
    s = as_user("governor")
    r = s.post("/api/simulator/run", json={"kind": "corporatize",
                                           "inputs": {"unit_id": unit_id(db, "MUN-CLN"), "mode": "corporatize"}})
    assert r.status_code == 200 and r.json()["plan_template"]["op_type"] == "convert_to_company"
    r = s.post("/api/simulator/run", json={"kind": "budget_cut", "inputs": {"pct": 0.1}})
    out = r.json()
    assert out["administrative"]["payroll_protected"] is True
    assert "payroll" not in out["administrative"]["cut_by_category"]
    r = s.post("/api/simulator/run", json={"kind": "new_unit", "inputs": {
        "name_en": "Local Police", "name_ar": "الشرطة المحلية",
        "staffing": [{"title": "Chief", "count": 1, "management": True}, {"title": "Officer", "count": 120}]}})
    assert r.status_code == 200 and r.json()["financial"]["base"]["annual_cost_full_operation"] > 0
    assert s.post("/api/simulator/run", json={"kind": "budget_cut", "inputs": {"pct": 2}}).status_code == 422


def test_simulation_scope_and_conversion_to_plan(as_user, db):
    works = as_user("works")
    r = works.post("/api/simulator/run", json={"kind": "merge", "inputs": {
        "unit_ids": [unit_id(db, "WRK-RD"), unit_id(db, "MUN-CLN")]}})
    assert r.status_code == 403
    r = works.post("/api/simulator/run", json={"kind": "merge", "save": True, "title": "Merge roads and lighting",
                                               "inputs": {"unit_ids": [unit_id(db, "WRK-RD"), unit_id(db, "WRK-LGT")]}})
    sid = r.json()["scenario_id"]
    r = works.post(f"/api/simulator/scenarios/{sid}/to-plan")
    assert r.status_code == 201
    plan = works.get(f"/api/restructuring/plans/{r.json()['plan_id']}").json()
    assert plan["source"] == "simulator" and plan["operations"][0]["op_type"] == "merge_units"
    assert works.post(f"/api/restructuring/plans/{plan['id']}/preview").json()["ok"]
    r = works.post(f"/api/simulator/scenarios/{sid}/to-decision")
    assert r.status_code == 201
    assert works.post(f"/api/simulator/scenarios/{sid}/rerun").json()["now"]["kind"] == "merge"


# ---------------------------------------------------------------- institutional memory
def test_decision_lifecycle_outcomes_search_and_timeline(as_user, db):
    rd = unit_id(db, "WRK-RD")
    works = as_user("works")
    r = works.post("/api/memory/decisions", json={
        "title": "توحيد فرق صيانة الحفر الليلية", "kind": "operational",
        "context": "Pothole repairs miss deadlines on night shifts.",
        "decision_text": "Create one night crew pool for all districts.", "rationale": "Shared dispatch",
        "review_date": (date.today() + timedelta(days=90)).isoformat(),
        "expected_outcomes": [{"metric": "Pothole SLA", "baseline": "58%", "target": "75%"}],
        "links": [{"entity_type": "org_unit", "entity_id": rd}]})
    assert r.status_code == 201
    did = r.json()["id"]
    assert works.post(f"/api/memory/decisions/{did}/propose").status_code == 200
    assert works.post(f"/api/memory/decisions/{did}/approve", json={"note": "self approve"}).status_code == 403
    assert works.get("/api/auth/me").json()["permissions"].count("decision.approve") == 0
    assert as_user("governor").post(f"/api/memory/decisions/{did}/approve", json={"note": "Go ahead"}).status_code == 200
    r = works.post(f"/api/memory/decisions/{did}/outcomes", json={"metric": "Pothole SLA", "expected": "75%",
                                                                  "actual": "69%", "assessment": "partial"})
    assert r.status_code == 201 and r.json()["outcomes"][0]["assessment"] == "partial"
    assert any(x["id"] == did for x in works.get("/api/memory/search", params={"q": "صيانة"}).json())
    assert any(x["id"] == did for x in works.get("/api/memory/search", params={"q": "night crew"}).json())
    tl = works.get(f"/api/memory/timeline/org_unit/{rd}").json()
    kinds = {x["kind"] for x in tl}
    assert {"decision", "outcome", "directive"} <= kinds
    # another minister cannot read decisions about a unit outside their scope
    assert as_user("municipal").get(f"/api/memory/decisions/{did}").status_code == 403


def test_governor_self_approves_executive_decisions_and_council_handles_regulatory(as_user):
    gov = as_user("governor")
    own = gov.post("/api/memory/decisions", json={
        "title": "Governor executive policy decision", "kind": "policy",
        "context": "A government-wide executive decision needs recording.",
        "decision_text": "Adopt the new executive policy.", "rationale": "Improve coordination.",
    }).json()
    assert gov.post(f"/api/memory/decisions/{own['id']}/propose").status_code == 200
    assert gov.post(f"/api/memory/decisions/{own['id']}/approve", json={"note": "Governor approval"}).status_code == 200

    proposer = as_user("works")
    regulatory = proposer.post("/api/memory/decisions", json={
        "title": "Regulatory decision for council", "kind": "regulatory",
        "context": "A regulatory decision requires council consideration.",
        "decision_text": "Adopt the proposed regulation.", "rationale": "Council vote required.",
    }).json()
    assert proposer.post(f"/api/memory/decisions/{regulatory['id']}/propose").status_code == 200
    assert gov.post(f"/api/memory/decisions/{regulatory['id']}/approve",
                    json={"note": "Governor cannot enact"}).status_code == 403
    council = as_user("council")
    approvals = council.get("/api/dashboard/executive").json().get("approvals", [])
    assert any(x["type"] == "decision" and x["id"] == regulatory["id"] for x in approvals)
    assert council.post(f"/api/memory/decisions/{regulatory['id']}/approve",
                        json={"note": "Minutes M-17; 8 for, 2 against"}).status_code == 200


def test_directives_tracking(as_user, db):
    gov = as_user("governor")
    lgt = unit_id(db, "WRK-LGT")
    r = gov.post("/api/memory/directives", json={"text": "Replace all failed lamps on the ring road within 10 days",
                                                 "unit_id": lgt, "due_date": (date.today() - timedelta(days=1)).isoformat()})
    assert r.status_code == 201 and r.json()["overdue"] is True
    did = r.json()["id"]
    works = as_user("works")
    r = works.post(f"/api/memory/directives/{did}/progress", json={"progress": 100, "note": "Completed"})
    assert r.status_code == 200 and r.json()["status"] == "done" and r.json()["overdue"] is False
    assert as_user("municipal").post(f"/api/memory/directives/{did}/progress",
                                     json={"progress": 50, "note": "partial"}).status_code == 403
    notes = works.get("/api/notifications").json()
    assert any("DIR-" in n["title"] for n in notes)


def test_handover_brief_generated_when_unit_head_changes(as_user, db):
    from app.core.models import Role, User
    admin = as_user("admin")
    wrk = unit_id(db, "WRK")
    role = db.scalar(select(Role).where(Role.key == "minister"))
    new_head = db.scalar(select(User).where(User.username == "planner"))
    r = admin.post("/api/admin/assignments", json={"user_id": new_head.id, "role_id": role.id, "scope_unit_id": wrk,
                                                   "is_unit_head": True, "reason": "New minister appointed"})
    assert r.status_code == 201 and r.json()["handover_brief_id"]
    planner = as_user("planner")
    brief = planner.get(f"/api/memory/handover/brief/{r.json()['handover_brief_id']}").json()
    c = brief["content"]
    assert c["unit"]["code"] == "WRK" and c["people"]["outgoing"] and c["people"]["incoming"]
    assert c["active_projects"] and "open_directives" in c and c["budget"]["allocated"] != "0"
    # previous head lost head status
    assert as_user("works").get(f"/api/org/units/{wrk}").status_code == 403


# ---------------------------------------------------------------- operations center
def test_layers_are_geojson_filtered_and_scoped(as_user, db):
    ops = as_user("ops")
    d = ops.get("/api/ops/layers/districts").json()
    assert d["type"] == "FeatureCollection" and len(d["features"]) == 9
    assert d["features"][0]["geometry"]["type"] == "MultiPolygon"
    req = ops.get("/api/ops/layers/requests").json()["features"]
    open_n = db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.status.in_(("open", "in_progress")), ServiceRequest.kind != "complaint",
        ServiceRequest.created_at >= func.now() - timedelta(days=90)))
    assert len(req) == open_n
    did = d["features"][0]["properties"]["id"]
    sub = ops.get("/api/ops/layers/requests", params={"district_id": did}).json()["features"]
    assert sub and all(f["properties"]["district_id"] == did for f in sub)
    bbox = ops.get("/api/ops/layers/requests", params={"bbox": "0,0,1,1"}).json()["features"]
    assert bbox == []
    fac = ops.get("/api/ops/layers/facilities").json()["features"]
    assert any(f["properties"]["kind"] == "police_station" for f in fac)  # police module enabled in the demo
    assert as_user("admin").put("/api/admin/modules/police", json={"enabled": False}).status_code == 200
    fac = ops.get("/api/ops/layers/facilities").json()["features"]
    assert fac and all(f["properties"]["kind"] != "police_station" for f in fac)  # hidden once police is disabled
    assert as_user("judge").get("/api/ops/layers/requests").status_code == 403  # no ops.read


def test_district_stats_use_spatial_join(as_user, db):
    ops = as_user("ops")
    rows = ops.get("/api/ops/districts").json()
    assert len(rows) == 9
    total_spatial = sum(r.get("open_requests", 0) for r in rows)
    total = db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.status.in_(("open", "in_progress"))))
    assert total_spatial == total  # every demo request lies inside exactly one district polygon
    assert all("requests_per_10k" in r for r in rows if r.get("open_requests"))


def test_incident_lifecycle_and_nearby(as_user, db):
    ops = as_user("ops")
    d = ops.get("/api/ops/layers/districts").json()["features"][4]
    ring = d["geometry"]["coordinates"][0][0]
    lon = sum(p[0] for p in ring[:4]) / 4
    lat = sum(p[1] for p in ring[:4]) / 4
    r = ops.post("/api/ops/incidents", json={"title": "Water main burst", "category": "infrastructure", "severity": 3,
                                             "lat": lat, "lon": lon})
    assert r.status_code == 201
    inc = r.json()
    assert inc["district_id"] == d["properties"]["id"]  # located by PostGIS
    r = ops.post(f"/api/ops/incidents/{inc['id']}/updates", json={"note": "Valve closed", "severity": 2})
    assert r.status_code == 201 and len(r.json()["updates"]) == 2
    near = ops.get(f"/api/ops/incidents/{inc['id']}/nearby", params={"radius_m": 3000}).json()
    assert all(x["distance_m"] <= 3000 for x in near["facilities"] + near["requests"])
    req_id = db.scalar(select(ServiceRequest.id).limit(1))
    assert ops.post(f"/api/ops/incidents/{inc['id']}/links", json={"entity_type": "service_request",
                                                                    "entity_id": req_id}).status_code == 201
    ops.post(f"/api/ops/incidents/{inc['id']}/updates", json={"note": "Repaired", "status": "resolved"})
    assert ops.post(f"/api/ops/incidents/{inc['id']}/updates", json={"note": "again"}).status_code == 409
    assert any(e["kind"] == "incident_update" for e in ops.get("/api/ops/feed").json())
    assert as_user("planner").post("/api/ops/incidents", json={"title": "x", "category": "fire", "lat": lat,
                                                               "lon": lon}).status_code == 403


# ---------------------------------------------------------------- command center
def test_command_center_adapts_to_role(as_user):
    gov = as_user("governor").get("/api/dashboard/executive").json()
    assert {"performance", "finance", "services", "projects", "risks", "directives", "districts", "insights"} <= set(gov["sections"])
    assert "approvals" in gov["sections"]  # demo has a proposed decision awaiting the governor
    assert gov["insights"] and all("link" in i for i in gov["insights"])
    assert all(r["link"].startswith("/org/") for r in gov["performance"])
    assert gov["government"]["is_demo"] is True
    works = as_user("works").get("/api/dashboard/executive").json()
    assert {r["code"] for r in works["performance"]} == {"WRK"}
    assert "risks" not in works["sections"] or works.get("risks")
    council = as_user("council").get("/api/dashboard/executive").json()
    assert "approvals" not in council["sections"]
    s = as_user("finance")
    assert s.put("/api/dashboard/layout", json={"layout": {"hidden": ["districts"]}}).status_code == 200
    assert s.get("/api/dashboard/layout").json() == {"hidden": ["districts"]}


def test_budget_totals_match_database(as_user, db):
    from app.finance.models import BudgetLine
    from app.org.models import OrgUnit
    fin = as_user("finance").get("/api/finance/summary").json()
    independent = [unit_id(db, c) for c in ("COURT", "AUDIT")]
    total = db.scalar(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out)).where(
        BudgetLine.year == fin["year"], BudgetLine.unit_id.not_in(independent)))
    assert Decimal(fin["allocated"]) == total.quantize(Decimal("0.01"))
    assert fin["excluded_independent_units"] == 2
    assert db.scalar(select(func.count()).select_from(OrgUnit)) == fin["units_in_scope"] + 2
