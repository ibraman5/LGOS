"""Procurement & contracts, HR operations, company ownership: budget control, SoD, conflicts of interest."""

from decimal import Decimal

from sqlalchemy import select

from app.companies.models import Company, OwnershipEvent
from app.finance.models import BudgetLine
from app.hr.models import Applicant, Employee, Position
from app.memory.models import Decision
from app.procurement.models import Bid, Tender, Vendor
from tests.conftest import unit_id


def avail(line: BudgetLine) -> Decimal:
    return line.allocated - line.transferred_out - line.spent - line.committed


def test_purchase_request_reserves_budget_and_enforces_sod(as_user, db):
    buyer, fin = as_user("buyer"), as_user("finance")
    unit = unit_id(db, "MUN-PRK")
    line = db.scalar(select(BudgetLine).where(BudgetLine.unit_id == unit, BudgetLine.category == "operations", BudgetLine.status == "active"))
    before = avail(line)
    r = buyer.post("/api/procurement/requests", json={"unit_id": unit, "budget_line_id": line.id, "title": "Playground equipment",
                                                      "estimated_amount": "100000"})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert buyer.post(f"/api/procurement/requests/{rid}/decide", json={"approve": True}).status_code == 403
    assert fin.post(f"/api/procurement/requests/{rid}/decide", json={"approve": True}).status_code == 200
    db.expire_all()
    assert avail(db.get(BudgetLine, line.id)) == before - Decimal(100000)
    big = buyer.post("/api/procurement/requests", json={"unit_id": unit, "budget_line_id": line.id, "title": "Far too expensive",
                                                        "estimated_amount": str(before * 2)}).json()["id"]
    r = fin.post(f"/api/procurement/requests/{big}/decide", json={"approve": True})
    assert r.status_code == 409 and "Insufficient budget" in r.text


def test_award_blocked_by_declared_conflict_and_needs_justification(as_user, db):
    fin = as_user("finance")
    t = db.scalar(select(Tender).where(Tender.status == "evaluation"))
    conflicted = db.scalar(select(Bid).join(Vendor, Vendor.id == Bid.vendor_id).where(Bid.tender_id == t.id,
                                                                                    Vendor.registration_no == "CR-70100"))
    body = {"start_date": "2027-01-01", "end_date": "2027-12-31"}
    r = fin.post(f"/api/procurement/tenders/{t.id}/award", json={"bid_id": conflicted.id, **body})
    assert r.status_code == 403 and "Conflict of interest" in r.text
    ranked = fin.get("/api/procurement/tenders").json()
    bids = next(x for x in ranked if x["id"] == t.id)["bids"]
    clean = [b for b in bids if b["vendor"]["registration_no"] != "CR-70100"]
    not_top = next(b for b in clean if b["id"] != bids[0]["id"])
    assert fin.post(f"/api/procurement/tenders/{t.id}/award", json={"bid_id": not_top["id"], **body}).status_code == 422
    top_clean = clean[0]
    note = None if top_clean["id"] == bids[0]["id"] else "Top-ranked bidder recused for conflict; next best value awarded."
    r = fin.post(f"/api/procurement/tenders/{t.id}/award", json={"bid_id": top_clean["id"], "note": note, **body})
    assert r.status_code == 200, r.text
    c = r.json()
    buyer = as_user("buyer")
    assert buyer.post(f"/api/procurement/contracts/{c['id']}/payments",
                      json={"amount": str(Decimal(c["value"]) + 1), "invoice_ref": "INV-1", "paid_on": "2027-02-01"}).status_code == 422
    line = db.get(BudgetLine, c["budget_line_id"])
    spent, committed = line.spent, line.committed
    r = buyer.post(f"/api/procurement/contracts/{c['id']}/payments", json={"amount": "1000", "invoice_ref": "INV-1", "paid_on": "2027-02-01"})
    assert r.status_code == 201
    db.expire_all()
    line = db.get(BudgetLine, c["budget_line_id"])
    assert line.spent == spent + 1000 and line.committed == committed - 1000


def test_leave_sod_balance_and_scope(as_user, db):
    hr, works, municipal = as_user("hr"), as_user("works"), as_user("municipal")
    emp = db.scalar(select(Employee).where(Employee.unit_id == unit_id(db, "WRK-RD")).limit(1))
    r = hr.post("/api/hr/leave", json={"employee_id": emp.id, "leave_type": "annual", "start_date": "2027-03-01", "end_date": "2027-03-05"})
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    assert hr.post(f"/api/hr/leave/{lid}/decide", json={"approve": True}).status_code == 403          # own request
    assert municipal.post(f"/api/hr/leave/{lid}/decide", json={"approve": True}).status_code == 403   # outside scope
    assert works.post(f"/api/hr/leave/{lid}/decide", json={"approve": True}).status_code == 200
    r = hr.post("/api/hr/leave", json={"employee_id": emp.id, "leave_type": "annual", "start_date": "2027-04-01", "end_date": "2027-05-30"})
    assert r.status_code == 409 and "balance" in r.text


def test_payroll_prepare_approve_post(as_user, db):
    hr, fin = as_user("hr"), as_user("finance")
    r = hr.post("/api/hr/payroll", json={"period": "2027-01"})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["employees"] > 400 and Decimal(run["total_net"]) < Decimal(run["total_gross"])
    assert hr.post(f"/api/hr/payroll/{run['id']}/approve").status_code == 403     # preparer lacks approval (and SoD)
    assert hr.post(f"/api/hr/payroll/{run['id']}/post").status_code == 409        # not approved yet
    assert fin.post(f"/api/hr/payroll/{run['id']}/approve").status_code == 200
    r = hr.post(f"/api/hr/payroll/{run['id']}/post")
    assert r.status_code == 200 and r.json()["status"] == "posted"
    assert as_user("works").get("/api/hr/payroll").status_code == 403             # payroll is sensitive


def test_hiring_fills_position(as_user, db):
    hr = as_user("hr")
    vac = hr.get("/api/hr/vacancies").json()[0]
    a = vac["applicants"][0]
    assert hr.post(f"/api/hr/applicants/{a['id']}/stage", json={"stage": "hired"}).status_code == 200
    db.expire_all()
    ap = db.get(Applicant, a["id"])
    assert ap.employee_id and db.get(Position, vac["position_id"]).status == "filled"
    assert all(x.stage in ("hired", "rejected") for x in db.scalars(select(Applicant).where(Applicant.vacancy_id == vac["id"])))


def test_privatization_needs_independent_approval_and_lands_in_memory(as_user, db):
    ev = db.scalar(select(OwnershipEvent).where(OwnershipEvent.status == "proposed"))
    fin, gov = as_user("finance"), as_user("governor")
    assert fin.post(f"/api/companies/ownership-events/{ev.id}/decide", json={"approve": True, "note": "self"}).status_code == 403
    assert gov.post(f"/api/companies/ownership-events/{ev.id}/decide", json={"approve": True, "note": "Approved by governor"}).status_code == 200
    r = fin.post(f"/api/companies/ownership-events/{ev.id}/execute")
    assert r.status_code == 200, r.text
    db.expire_all()
    c = db.get(Company, ev.company_id)
    assert c.ownership_pct == Decimal(35) and c.relationship == "joint"
    d = db.scalar(select(Decision).where(Decision.ref == r.json()["decision_ref"]))
    assert d.status == "approved" and d.source == "companies"
    flags = gov.get("/api/companies/integrity/flags").json()
    assert any(f["kind"] == "vendor_interest" for f in flags)
