"""Procurement, contracts, commitments and assets API.

Controls enforced:
  * budget: a purchase request is approved only if the line has enough *available* money; approval reserves
    it (commitment); payments consume it; completion releases the rest;
  * separation of duties: requester != approver; requester != awarder;
  * conflict of interest: anyone with an active declared interest in a vendor cannot award to it or pay it;
  * blacklisted/suspended vendors cannot bid or be awarded.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, utcnow
from app.finance.models import BudgetLine, MonthlySpend
from app.oversight.api import active_interest
from app.procurement.models import Asset, Bid, Commitment, Contract, ContractPayment, PurchaseRequest, Tender, Vendor

router = APIRouter(prefix="/api/procurement", tags=["procurement"], dependencies=[Depends(require_module("procurement"))])


def available(line: BudgetLine) -> Decimal:
    return line.allocated - line.transferred_out - line.spent - line.committed


def _money(v) -> str:
    return str(v) if v is not None else None


def _seq(db: Session, model, prefix: str) -> str:
    n = (db.scalar(select(func.count()).select_from(model)) or 0) + 1
    return f"{prefix}-{utcnow():%Y}-{n:04d}"


def _commit_open(db: Session, line: BudgetLine, source_type: str, source_id: int, amount: Decimal) -> Commitment:
    c = Commitment(budget_line_id=line.id, source_type=source_type, source_id=source_id, amount=amount, open_amount=amount)
    line.committed += amount
    db.add(c)
    return c


def _release(db: Session, source_type: str, source_id: int, status: str = "released") -> Decimal:
    released = Decimal(0)
    for c in db.scalars(select(Commitment).where(Commitment.source_type == source_type, Commitment.source_id == source_id,
                                                 Commitment.status == "open")):
        line = db.get(BudgetLine, c.budget_line_id)
        line.committed -= c.open_amount
        released += c.open_amount
        c.open_amount, c.status = Decimal(0), status
    return released


# ---------------------------------------------------------------- vendors
class VendorIn(BaseModel):
    name_ar: str = Field(..., min_length=2)
    name_en: str = Field(..., min_length=2)
    registration_no: str = Field(..., min_length=3)
    category: str | None = None


def vendor_out(v: Vendor) -> dict:
    return {k: getattr(v, k) for k in ("id", "name_ar", "name_en", "registration_no", "category", "status", "company_id")} | \
        {"rating": _money(v.rating)}


@router.get("/vendors")
def vendors(db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    return [vendor_out(v) for v in db.scalars(select(Vendor).order_by(Vendor.name_en))]


@router.post("/vendors", status_code=201)
def add_vendor(body: VendorIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request", "contracts.manage"))):
    if db.scalar(select(Vendor.id).where(Vendor.registration_no == body.registration_no)):
        raise HTTPException(409, "Vendor already registered.")
    v = Vendor(**body.model_dump())
    db.add(v)
    db.flush()
    audit.record(db, actor=p, action="vendor.add", entity_type="vendor", entity_id=v.id, summary=f"Vendor {v.name_en} registered", ip=p.ip)
    db.commit()
    return vendor_out(v)


class VendorStatusIn(BaseModel):
    status: str = Field(..., pattern="^(active|suspended|blacklisted)$")
    reason: str = Field(..., min_length=5)


@router.post("/vendors/{vid}/status")
def vendor_status(vid: int, body: VendorStatusIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.approve"))):
    v = db.get(Vendor, vid)
    if v is None:
        raise HTTPException(404, "Not found")
    v.status = body.status
    audit.record(db, actor=p, action="vendor.status", entity_type="vendor", entity_id=v.id,
                 summary=f"Vendor {v.name_en} -> {v.status}", justification=body.reason, ip=p.ip)
    db.commit()
    return vendor_out(v)


# ---------------------------------------------------------------- purchase requests
class PRIn(BaseModel):
    unit_id: int
    budget_line_id: int
    title: str = Field(..., min_length=5)
    justification: str | None = None
    estimated_amount: Decimal = Field(..., gt=0)
    method: str = Field("open_tender", pattern="^(open_tender|limited|direct)$")
    project_id: int | None = None


def pr_out(r: PurchaseRequest) -> dict:
    return {k: getattr(r, k) for k in ("id", "ref", "unit_id", "budget_line_id", "project_id", "title", "justification", "method",
                                       "status", "requested_by", "approved_by", "decided_at", "decision_note", "created_at")} | \
        {"estimated_amount": str(r.estimated_amount)}


def _pr(db: Session, p: Principal, rid: int, perm: str) -> PurchaseRequest:
    r = db.get(PurchaseRequest, rid)
    if r is None or not (p.can(perm, unit_id=r.unit_id) or p.can("procurement.read", unit_id=r.unit_id)):
        raise HTTPException(404, "Not found")
    if not p.can(perm, unit_id=r.unit_id):
        raise forbid()
    return r


@router.get("/requests")
def requests(status: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    scope = p.unit_scope("procurement.read")
    q = select(PurchaseRequest).where(PurchaseRequest.unit_id.in_(scope)).order_by(PurchaseRequest.created_at.desc())
    if status:
        q = q.where(PurchaseRequest.status == status)
    return [pr_out(r) for r in db.scalars(q)]


@router.post("/requests", status_code=201)
def raise_request(body: PRIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request"))):
    if not p.can("procurement.request", unit_id=body.unit_id):
        raise forbid()
    line = db.get(BudgetLine, body.budget_line_id)
    if line is None or line.unit_id != body.unit_id or line.status != "active":
        raise HTTPException(422, "Choose an active budget line of the same unit.")
    r = PurchaseRequest(ref=_seq(db, PurchaseRequest, "PR"), requested_by=p.id, status="submitted", **body.model_dump())
    db.add(r)
    db.flush()
    audit.record(db, actor=p, action="procurement.request", entity_type="purchase_request", entity_id=r.id,
                 summary=f"{r.ref}: {r.title} ({r.estimated_amount})", ip=p.ip)
    db.commit()
    return pr_out(r)


class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


@router.post("/requests/{rid}/decide")
def decide(rid: int, body: DecideIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.approve"))):
    r = _pr(db, p, rid, "procurement.approve")
    if r.status != "submitted":
        raise HTTPException(409, f"Request is {r.status}.")
    if r.requested_by == p.id:
        raise forbid("Separation of duties: you cannot approve your own purchase request.")
    if body.approve:
        line = db.scalar(select(BudgetLine).where(BudgetLine.id == r.budget_line_id).with_for_update())
        if line.status != "active":
            raise HTTPException(409, "The budget line is closed (e.g. after restructuring); re-raise against the successor line.")
        if available(line) < r.estimated_amount:
            raise HTTPException(409, f"Insufficient budget: available {available(line)}, requested {r.estimated_amount}.")
        _commit_open(db, line, "purchase_request", r.id, r.estimated_amount)
        r.status = "approved"
    else:
        if not (body.note and len(body.note) >= 5):
            raise HTTPException(422, "A reason is required to reject.")
        r.status = "rejected"
    r.approved_by, r.decided_at, r.decision_note = p.id, utcnow(), body.note
    audit.record(db, actor=p, action=f"procurement.{r.status}", entity_type="purchase_request", entity_id=r.id,
                 summary=f"{r.ref} {r.status}", approved_by=p.id if body.approve else None, ip=p.ip)
    db.commit()
    return pr_out(r)


# ---------------------------------------------------------------- tenders & bids
class TenderIn(BaseModel):
    purchase_request_id: int
    closes_at: datetime
    price_weight: float = Field(0.6, ge=0, le=1)


def tender_out(t: Tender, db: Session) -> dict:
    bids = db.execute(select(Bid, Vendor).join(Vendor, Vendor.id == Bid.vendor_id).where(Bid.tender_id == t.id)).all()
    pw = Decimal(str(t.criteria.get("price_weight", 0.6)))
    tw = Decimal(1) - pw
    low = min((b.amount for b, _ in bids if b.status != "disqualified"), default=None)
    scored = []
    for b, v in bids:
        score = None
        if low and b.status != "disqualified":
            score = (pw * (low / b.amount * 100) + tw * b.technical_score).quantize(Decimal("0.01"))
        scored.append({"id": b.id, "vendor": vendor_out(v), "amount": str(b.amount), "technical_score": str(b.technical_score),
                       "score": str(score) if score is not None else None, "status": b.status})
    scored.sort(key=lambda x: -(Decimal(x["score"]) if x["score"] else Decimal(-1)))
    return {k: getattr(t, k) for k in ("id", "ref", "purchase_request_id", "status", "closes_at", "criteria", "awarded_bid_id",
                                       "award_note")} | {"bids": scored}


@router.get("/tenders")
def tenders(db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    scope = p.unit_scope("procurement.read")
    rows = db.execute(select(Tender, PurchaseRequest).join(PurchaseRequest, PurchaseRequest.id == Tender.purchase_request_id)
                      .where(PurchaseRequest.unit_id.in_(scope)).order_by(Tender.created_at.desc())).all()
    return [tender_out(t, db) | {"title": r.title, "unit_id": r.unit_id, "estimated_amount": str(r.estimated_amount)} for t, r in rows]


@router.post("/tenders", status_code=201)
def open_tender(body: TenderIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request"))):
    r = _pr(db, p, body.purchase_request_id, "procurement.request")
    if r.status != "approved":
        raise HTTPException(409, "Only approved purchase requests can be tendered.")
    t = Tender(ref=_seq(db, Tender, "TND"), purchase_request_id=r.id, closes_at=body.closes_at,
               criteria={"price_weight": body.price_weight, "technical_weight": round(1 - body.price_weight, 2)})
    r.status = "tendering"
    db.add(t)
    db.flush()
    audit.record(db, actor=p, action="tender.open", entity_type="tender", entity_id=t.id, summary=f"{t.ref} opened for {r.ref}", ip=p.ip)
    db.commit()
    return tender_out(t, db)


class BidIn(BaseModel):
    vendor_id: int
    amount: Decimal = Field(..., gt=0)
    technical_score: Decimal = Field(..., ge=0, le=100)


@router.post("/tenders/{tid}/bids", status_code=201)
def add_bid(tid: int, body: BidIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request"))):
    t = db.get(Tender, tid)
    if t is None:
        raise HTTPException(404, "Not found")
    _pr(db, p, t.purchase_request_id, "procurement.request")
    if t.status != "open":
        raise HTTPException(409, "Tender is not open for bids.")
    v = db.get(Vendor, body.vendor_id)
    if v is None or v.status != "active":
        raise HTTPException(409, "Vendor is not eligible (suspended or blacklisted).")
    if db.scalar(select(Bid.id).where(Bid.tender_id == t.id, Bid.vendor_id == v.id)):
        raise HTTPException(409, "This vendor already bid.")
    db.add(Bid(tender_id=t.id, **body.model_dump()))
    db.commit()
    return tender_out(t, db)


@router.post("/tenders/{tid}/close")
def close_tender(tid: int, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request", "procurement.award"))):
    t = db.get(Tender, tid)
    if t is None:
        raise HTTPException(404, "Not found")
    if t.status != "open":
        raise HTTPException(409, f"Tender is {t.status}.")
    t.status = "evaluation"
    audit.record(db, actor=p, action="tender.close", entity_type="tender", entity_id=t.id, summary=f"{t.ref} closed for evaluation", ip=p.ip)
    db.commit()
    return tender_out(t, db)


class AwardIn(BaseModel):
    bid_id: int
    note: str | None = None
    start_date: date
    end_date: date


@router.post("/tenders/{tid}/award")
def award(tid: int, body: AwardIn, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.award"))):
    t = db.get(Tender, tid)
    if t is None:
        raise HTTPException(404, "Not found")
    r = _pr(db, p, t.purchase_request_id, "procurement.award")
    if t.status != "evaluation":
        raise HTTPException(409, "Close the tender for evaluation before awarding.")
    if r.requested_by == p.id:
        raise forbid("Separation of duties: the requester cannot award the tender.")
    b = db.get(Bid, body.bid_id)
    if b is None or b.tender_id != t.id or b.status == "disqualified":
        raise HTTPException(422, "Invalid bid.")
    v = db.get(Vendor, b.vendor_id)
    if v.status != "active":
        raise HTTPException(409, "Vendor is not eligible.")
    if active_interest(db, p.id, vendor_id=v.id, company_id=v.company_id):
        audit.record(db, actor=p, action="integrity.conflict_blocked", entity_type="tender", entity_id=t.id,
                     summary=f"Award of {t.ref} blocked: declared interest in vendor {v.name_en}", sensitive=True, ip=p.ip)
        db.commit()
        raise forbid("Conflict of interest: you declared an interest in this vendor. Another official must award.")
    ranked = tender_out(t, db)["bids"]
    if ranked and ranked[0]["id"] != b.id and not (body.note and len(body.note) >= 20):
        raise HTTPException(422, "Awarding to a bid that is not top-ranked requires a written justification (20+ characters).")
    if body.end_date <= body.start_date:
        raise HTTPException(422, "end_date must be after start_date")
    line = db.scalar(select(BudgetLine).where(BudgetLine.id == r.budget_line_id).with_for_update())
    reserved = _release(db, "purchase_request", r.id, "consumed")
    if available(line) < b.amount:
        db.rollback()
        raise HTTPException(409, f"Insufficient budget for this bid: available {available(line) + reserved}, bid {b.amount}.")
    c = Contract(ref=_seq(db, Contract, "CNT"), title=r.title, vendor_id=v.id, unit_id=r.unit_id, budget_line_id=line.id,
                 tender_id=t.id, project_id=r.project_id, value=b.amount, start_date=body.start_date, end_date=body.end_date)
    db.add(c)
    db.flush()
    _commit_open(db, line, "contract", c.id, b.amount)
    for other in db.scalars(select(Bid).where(Bid.tender_id == t.id)):
        other.status = "won" if other.id == b.id else ("lost" if other.status != "disqualified" else other.status)
    t.status, t.awarded_bid_id, t.awarded_by, t.award_note = "awarded", b.id, p.id, body.note
    r.status = "awarded"
    audit.record(db, actor=p, action="tender.award", entity_type="tender", entity_id=t.id,
                 summary=f"{t.ref} awarded to {v.name_en} for {b.amount}; contract {c.ref}", justification=body.note, ip=p.ip)
    db.commit()
    return contract_out(c, db)


# ---------------------------------------------------------------- contracts
def contract_out(c: Contract, db: Session) -> dict:
    v = db.get(Vendor, c.vendor_id)
    today = date.today()
    return {k: getattr(c, k) for k in ("id", "ref", "title", "unit_id", "budget_line_id", "tender_id", "project_id", "start_date",
                                       "end_date", "status")} | {
        "vendor": vendor_out(v), "value": str(c.value), "paid": str(c.paid), "remaining": str(c.value - c.paid),
        "performance": _money(c.performance),
        "expiring_soon": c.status == "active" and c.end_date <= today + timedelta(days=60),
        "elapsed_pct": round(min(1, max(0, (today - c.start_date).days / max(1, (c.end_date - c.start_date).days))) * 100),
        "paid_pct": round(float(c.paid / c.value * 100), 1) if c.value else 0}


@router.get("/contracts")
def contracts(status: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    scope = p.unit_scope("procurement.read")
    q = select(Contract).where(Contract.unit_id.in_(scope)).order_by(Contract.end_date)
    if status:
        q = q.where(Contract.status == status)
    return [contract_out(c, db) for c in db.scalars(q)]


@router.get("/contracts/{cid}")
def contract(cid: int, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    c = db.get(Contract, cid)
    if c is None or not p.can("procurement.read", unit_id=c.unit_id):
        raise HTTPException(404, "Not found")
    out = contract_out(c, db)
    out["payments"] = [{"amount": str(x.amount), "invoice_ref": x.invoice_ref, "paid_on": x.paid_on}
                       for x in db.scalars(select(ContractPayment).where(ContractPayment.contract_id == c.id).order_by(ContractPayment.paid_on))]
    return out


class PaymentIn(BaseModel):
    amount: Decimal = Field(..., gt=0)
    invoice_ref: str = Field(..., min_length=3)
    paid_on: date


@router.post("/contracts/{cid}/payments", status_code=201)
def pay(cid: int, body: PaymentIn, db: Session = Depends(get_db), p: Principal = Depends(require("contracts.manage"))):
    c = db.get(Contract, cid)
    if c is None or not p.can("contracts.manage", unit_id=c.unit_id):
        raise HTTPException(404, "Not found")
    if c.status != "active":
        raise HTTPException(409, f"Contract is {c.status}.")
    v = db.get(Vendor, c.vendor_id)
    if active_interest(db, p.id, vendor_id=v.id, company_id=v.company_id):
        raise forbid("Conflict of interest: you declared an interest in this vendor.")
    if c.paid + body.amount > c.value:
        raise HTTPException(422, f"Payment exceeds the contract value (remaining {c.value - c.paid}).")
    line = db.scalar(select(BudgetLine).where(BudgetLine.id == c.budget_line_id).with_for_update())
    com = db.scalar(select(Commitment).where(Commitment.source_type == "contract", Commitment.source_id == c.id,
                                             Commitment.status == "open"))
    use = min(body.amount, com.open_amount) if com else Decimal(0)
    if com:
        com.open_amount -= use
        line.committed -= use
        if com.open_amount == 0:
            com.status = "consumed"
    line.spent += body.amount
    c.paid += body.amount
    db.add(ContractPayment(contract_id=c.id, amount=body.amount, invoice_ref=body.invoice_ref, paid_on=body.paid_on, recorded_by=p.id))
    db.add(MonthlySpend(line_id=line.id, month=body.paid_on.replace(day=1), amount=body.amount))
    audit.record(db, actor=p, action="contract.payment", entity_type="contract", entity_id=c.id,
                 summary=f"{c.ref}: paid {body.amount} (invoice {body.invoice_ref})", ip=p.ip)
    db.commit()
    return contract(cid, db, p)


class CloseContractIn(BaseModel):
    status: str = Field(..., pattern="^(completed|terminated)$")
    performance: Decimal | None = Field(None, ge=1, le=5)
    note: str = Field(..., min_length=5)


@router.post("/contracts/{cid}/close")
def close_contract(cid: int, body: CloseContractIn, db: Session = Depends(get_db), p: Principal = Depends(require("contracts.manage"))):
    c = db.get(Contract, cid)
    if c is None or not p.can("contracts.manage", unit_id=c.unit_id):
        raise HTTPException(404, "Not found")
    if c.status != "active":
        raise HTTPException(409, f"Contract is {c.status}.")
    released = _release(db, "contract", c.id)
    c.status, c.performance = body.status, body.performance
    if body.performance is not None:
        v = db.get(Vendor, c.vendor_id)
        rated = [x.performance for x in db.scalars(select(Contract).where(Contract.vendor_id == v.id, Contract.performance.is_not(None)))]
        v.rating = (sum(rated) / len(rated)).quantize(Decimal("0.01")) if rated else body.performance
    audit.record(db, actor=p, action=f"contract.{body.status}", entity_type="contract", entity_id=c.id,
                 summary=f"{c.ref} {body.status}; released {released}", justification=body.note, ip=p.ip)
    db.commit()
    return contract(cid, db, p)


# ---------------------------------------------------------------- assets
class AssetIn(BaseModel):
    code: str = Field(..., min_length=2)
    name_ar: str
    name_en: str
    category: str = Field(..., pattern="^(building|vehicle|equipment|it|land|infrastructure)$")
    unit_id: int
    facility_id: int | None = None
    acquired_on: date
    cost: Decimal = Field(..., gt=0)
    useful_life_years: int = Field(5, ge=0, le=100)
    salvage_value: Decimal = Field(Decimal(0), ge=0)
    is_critical: bool = False


def asset_out(a: Asset) -> dict:
    return {k: getattr(a, k) for k in ("id", "code", "name_ar", "name_en", "category", "unit_id", "facility_id", "acquired_on",
                                       "useful_life_years", "status", "disposed_on", "is_critical", "company_id")} | {
        "cost": str(a.cost), "book_value": str(a.book_value(date.today()))}


@router.get("/assets")
def assets(category: str | None = None, db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read", "assets.manage"))):
    scope = p.unit_scope("procurement.read") | p.unit_scope("assets.manage")
    q = select(Asset).where(Asset.unit_id.in_(scope)).order_by(Asset.code)
    if category:
        q = q.where(Asset.category == category)
    rows = list(db.scalars(q))
    today = date.today()
    by_cat: dict[str, dict] = {}
    for a in rows:
        x = by_cat.setdefault(a.category, {"category": a.category, "count": 0, "cost": Decimal(0), "book_value": Decimal(0)})
        if a.status != "disposed":
            x["count"] += 1
            x["cost"] += a.cost
            x["book_value"] += a.book_value(today)
    return {"items": [asset_out(a) for a in rows],
            "by_category": [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in x.items()} for x in by_cat.values()]}


@router.post("/assets", status_code=201)
def add_asset(body: AssetIn, db: Session = Depends(get_db), p: Principal = Depends(require("assets.manage"))):
    if not p.can("assets.manage", unit_id=body.unit_id):
        raise forbid()
    if db.scalar(select(Asset.id).where(Asset.code == body.code)):
        raise HTTPException(409, "Asset code already used.")
    a = Asset(**body.model_dump())
    db.add(a)
    db.flush()
    audit.record(db, actor=p, action="asset.add", entity_type="asset", entity_id=a.id, summary=f"Asset {a.code} registered", ip=p.ip)
    db.commit()
    return asset_out(a)


class AssetStatusIn(BaseModel):
    status: str = Field(..., pattern="^(in_service|maintenance|disposed)$")
    note: str = Field(..., min_length=3)


@router.post("/assets/{aid}/status")
def asset_status(aid: int, body: AssetStatusIn, db: Session = Depends(get_db), p: Principal = Depends(require("assets.manage"))):
    a = db.get(Asset, aid)
    if a is None or not p.can("assets.manage", unit_id=a.unit_id):
        raise HTTPException(404, "Not found")
    if a.status == "disposed":
        raise HTTPException(409, "Asset is disposed.")
    a.status = body.status
    if body.status == "disposed":
        a.disposed_on = date.today()
    audit.record(db, actor=p, action="asset.status", entity_type="asset", entity_id=a.id, summary=f"{a.code} -> {a.status}",
                 justification=body.note, ip=p.ip)
    db.commit()
    return asset_out(a)


# ---------------------------------------------------------------- overview
@router.get("/summary")
def summary(db: Session = Depends(get_db), p: Principal = Depends(require("procurement.read"))):
    scope = p.unit_scope("procurement.read")
    year = utcnow().year
    lines = db.scalars(select(BudgetLine).where(BudgetLine.unit_id.in_(scope), BudgetLine.year == year, BudgetLine.status == "active")).all()
    active = db.scalars(select(Contract).where(Contract.unit_id.in_(scope), Contract.status == "active")).all()
    soon = [c for c in active if c.end_date <= date.today() + timedelta(days=60)]
    pending = db.scalar(select(func.count()).select_from(PurchaseRequest).where(PurchaseRequest.unit_id.in_(scope),
                                                                                  PurchaseRequest.status == "submitted")) or 0
    return {"year": year,
            "allocated": str(sum((x.allocated - x.transferred_out for x in lines), Decimal(0))),
            "spent": str(sum((x.spent for x in lines), Decimal(0))),
            "committed": str(sum((x.committed for x in lines), Decimal(0))),
            "available": str(sum((available(x) for x in lines), Decimal(0))),
            "active_contracts": len(active), "active_contract_value": str(sum((c.value for c in active), Decimal(0))),
            "expiring_60d": len(soon), "pending_requests": pending,
            "open_tenders": db.scalar(select(func.count()).select_from(Tender).join(PurchaseRequest, PurchaseRequest.id == Tender.purchase_request_id)
                                      .where(PurchaseRequest.unit_id.in_(scope), Tender.status.in_(("open", "evaluation")))) or 0}


@router.get("/lines")
def lines(unit_id: int = Query(...), db: Session = Depends(get_db), p: Principal = Depends(require("procurement.request", "procurement.read"))):
    if not (p.can("procurement.request", unit_id=unit_id) or p.can("procurement.read", unit_id=unit_id)):
        raise forbid()
    return [{"id": x.id, "year": x.year, "category": x.category, "available": str(available(x)), "allocated": str(x.allocated)}
            for x in db.scalars(select(BudgetLine).where(BudgetLine.unit_id == unit_id, BudgetLine.status == "active")
                                .order_by(BudgetLine.year.desc(), BudgetLine.category))]
