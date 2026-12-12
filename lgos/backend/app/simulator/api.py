"""Policy simulator API: run, save, and turn a scenario into a draft restructuring plan or decision."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.authz import Principal
from app.core.deps import forbid, require, require_module
from app.db import get_db, jsonable
from app.memory.api import DecisionIn, LinkIn, create_decision
from app.restructuring.api import OperationIn, PlanIn, new_plan
from app.simulator import engine
from app.simulator.models import Scenario

router = APIRouter(prefix="/api/simulator", tags=["simulator"], dependencies=[Depends(require_module("simulator"))])


class RunIn(BaseModel):
    kind: str
    inputs: dict
    assumptions: dict | None = None
    save: bool = False
    title: str | None = Field(None, max_length=300)


def _unit_ids(inputs: dict) -> set[int]:
    ids = {int(x) for x in inputs.get("unit_ids", [])}
    for k in ("unit_id", "target_id"):
        if inputs.get(k):
            ids.add(int(inputs[k]))
    ids |= {int(t["unit_id"]) for t in inputs.get("transfer_from") or []}
    return ids


def _check(p: Principal, inputs: dict, kind: str) -> None:
    ids = _unit_ids(inputs)
    if not ids and not p.has_global("simulator.run"):
        raise forbid("Government-wide scenarios need government-wide simulator access.")
    if kind == "new_unit" and not p.has_global("simulator.run"):
        raise forbid("New-unit scenarios use government-wide salary averages; they need government-wide access.")
    outside = [u for u in ids if not p.can("simulator.run", u)]
    if outside:
        raise forbid(f"Your simulator access does not cover units {outside}.")


@router.get("/kinds")
def kinds(p: Principal = Depends(require("simulator.run"))):
    return [{"kind": k, **engine.KIND_META[k], "assumptions": [a.as_dict() for a in engine.ASSUMPTIONS[k]]}
            for k in engine.SIMULATORS]


@router.post("/run")
def run(body: RunIn, p: Principal = Depends(require("simulator.run")), db: Session = Depends(get_db)):
    _check(p, body.inputs, body.kind)
    try:
        result = engine.run(db, body.kind, body.inputs, body.assumptions)
    except engine.SimulationError as e:
        raise HTTPException(422, str(e)) from None
    if body.save:
        sc = Scenario(kind=body.kind, title=body.title or result["headline"]["en"][:300], inputs=body.inputs,
                      assumptions=body.assumptions or {}, results=jsonable(result), data_as_of=result["data_as_of"],
                      created_by=p.id)
        db.add(sc)
        db.flush()
        audit.record(db, actor=p, action="simulator.save", entity_type="scenario", entity_id=sc.id,
                     summary=f"Scenario saved: {sc.title}")
        db.commit()
        result["scenario_id"] = sc.id
    return result


def _scenario(db: Session, sid: int, p: Principal) -> Scenario:
    sc = db.get(Scenario, sid)
    if sc is None:
        raise HTTPException(404, "Scenario not found")
    _check(p, sc.inputs, sc.kind)
    return sc


@router.get("/scenarios")
def list_scenarios(p: Principal = Depends(require("simulator.run")), db: Session = Depends(get_db)):
    out = []
    for sc in db.scalars(select(Scenario).order_by(Scenario.id.desc()).limit(200)):
        if all(p.can("simulator.run", u) for u in _unit_ids(sc.inputs)) or p.has_global("simulator.run"):
            out.append({"id": sc.id, "kind": sc.kind, "title": sc.title, "created_at": sc.created_at,
                        "created_by": sc.created_by, "plan_id": sc.plan_id, "decision_id": sc.decision_id,
                        "headline": sc.results.get("headline")})
    return out


@router.get("/scenarios/{sid}")
def get_scenario(sid: int, p: Principal = Depends(require("simulator.run")), db: Session = Depends(get_db)):
    sc = _scenario(db, sid, p)
    return {"id": sc.id, "kind": sc.kind, "title": sc.title, "inputs": sc.inputs, "assumptions": sc.assumptions,
            "results": sc.results, "data_as_of": sc.data_as_of, "created_at": sc.created_at,
            "plan_id": sc.plan_id, "decision_id": sc.decision_id}


@router.post("/scenarios/{sid}/rerun")
def rerun(sid: int, p: Principal = Depends(require("simulator.run")), db: Session = Depends(get_db)):
    """Same inputs and assumptions on today's data – shows how the picture changed since it was saved."""
    sc = _scenario(db, sid, p)
    now = engine.run(db, sc.kind, sc.inputs, sc.assumptions)
    return {"saved": sc.results, "now": now}


@router.post("/scenarios/{sid}/to-plan", status_code=201)
def to_plan(sid: int, p: Principal = Depends(require("org.restructure.draft")), db: Session = Depends(get_db)):
    sc = _scenario(db, sid, p)
    tpl = sc.results.get("plan_template")
    if not tpl:
        raise HTTPException(409, "This scenario type has no structural change to turn into a plan.")
    if sc.plan_id:
        raise HTTPException(409, f"Already converted to plan {sc.plan_id}.")
    headline = sc.results["headline"]
    plan = new_plan(db, p.id, PlanIn(
        title=sc.title[:300], justification=f"From simulation #{sc.id}: {headline['en']}\n{headline['ar']}",
        operations=[OperationIn(op_type=tpl["op_type"], params=tpl["params"], note=f"scenario {sc.id}")]),
        source="simulator", source_ref=str(sc.id))
    sc.plan_id = plan.id
    audit.record(db, actor=p, action="simulator.to_plan", entity_type="scenario", entity_id=sc.id,
                 summary=f"Scenario {sc.id} converted to draft plan {plan.ref}")
    db.commit()
    return {"plan_id": plan.id, "ref": plan.ref}


@router.post("/scenarios/{sid}/to-decision", status_code=201)
def to_decision(sid: int, p: Principal = Depends(require("memory.write")), db: Session = Depends(get_db)):
    sc = _scenario(db, sid, p)
    r = sc.results
    base = r["financial"]["base"]
    unit_links = [LinkIn(entity_type="org_unit", entity_id=u) for u in sorted(_unit_ids(sc.inputs))]
    d = create_decision(db, DecisionIn(
        title=sc.title[:300], kind="structural" if sc.kind in ("merge", "corporatize", "new_unit") else "financial",
        context=f"{r['headline']['ar']}\n{r['headline']['en']}",
        options=[{"title": "Proceed as simulated", "chosen": True}, {"title": "Status quo", "chosen": False}],
        decision_text="(draft from simulation – to be completed by the proposer)",
        rationale=f"Simulation #{sc.id} (data as of {sc.data_as_of}). Base case: {base}",
        expected_outcomes=[{"metric": k, "target": v} for k, v in base.items() if isinstance(v, int | float)][:6],
        links=[*unit_links, LinkIn(entity_type="scenario", entity_id=sc.id)]), p.id, source="simulator")
    sc.decision_id = d.id
    audit.record(db, actor=p, action="simulator.to_decision", entity_type="scenario", entity_id=sc.id,
                 summary=f"Scenario {sc.id} recorded as draft decision {d.ref}")
    db.commit()
    return {"decision_id": d.id, "ref": d.ref}
