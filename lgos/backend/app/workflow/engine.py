"""Workflow engine: validate definitions, open cases, move them through stages, enforce SLAs.

Everything here is driven by the definition's data. Conditions are a tiny, safe expression language
({field, op, value}) evaluated against the applicant's form - never `eval`.
"""

from __future__ import annotations

import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.notify import nearest_heads, notify
from app.db import utcnow
from app.org.models import OrgUnit
from app.workflow.models import OPEN_CASE, Case, CaseAttachment, CaseEvent, WorkflowDefinition

ACTIONS = ("approve", "return", "reject")
FIELD_TYPES = ("text", "textarea", "number", "date", "select", "boolean")
OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "truthy")
MAX_ESCALATION = 3


class WorkflowError(Exception):
    def __init__(self, problems: list[str] | str, status: int = 409):
        self.problems = [problems] if isinstance(problems, str) else problems
        self.status = status
        super().__init__("; ".join(self.problems))


# ---------------------------------------------------------------- conditions & fees
def _num(v: Any) -> Decimal | None:
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def cond_ok(cond: dict | None, data: dict) -> bool:
    if not cond:
        return True
    v, op, target = data.get(cond.get("field")), cond.get("op", "eq"), cond.get("value")
    if op == "truthy":
        return bool(v) and v not in ("false", "0", "no")
    if op == "in":
        return v in (target or [])
    if op in ("eq", "ne"):
        same = str(v) == str(target)
        return same if op == "eq" else not same
    a, b = _num(v), _num(target)
    if a is None or b is None:
        return False
    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]


def route_for(snapshot: dict, data: dict) -> list[str]:
    return [s["key"] for s in snapshot["stages"] if cond_ok(s.get("when"), data)]


def compute_fees(snapshot: dict, data: dict) -> tuple[Decimal, list[dict]]:
    total, lines = Decimal(0), []
    for r in snapshot.get("fee_rules", []):
        if not cond_ok(r.get("when"), data):
            continue
        amount = _num(r.get("amount")) or Decimal(0)
        if r.get("per_field"):
            amount *= _num(data.get(r["per_field"])) or Decimal(0)
        amount = amount.quantize(Decimal("0.01"))
        if amount:
            lines.append({"label_ar": r.get("label_ar"), "label_en": r.get("label_en"), "amount": str(amount)})
            total += amount
    return total, lines


def validate_form(schema: list[dict], data: dict) -> list[str]:
    problems = []
    keys = {f["key"] for f in schema}
    for k in data:
        if k not in keys:
            problems.append(f"unknown field '{k}'")
    for f in schema:
        v = data.get(f["key"])
        if f.get("required") and (v is None or v == ""):
            problems.append(f"'{f['key']}' is required")
            continue
        if v in (None, ""):
            continue
        t = f.get("type", "text")
        if t == "number" and _num(v) is None:
            problems.append(f"'{f['key']}' must be a number")
        if t == "select" and f.get("options") and v not in f["options"]:
            problems.append(f"'{f['key']}' must be one of {f['options']}")
        if t in ("text", "textarea") and len(str(v)) > 4000:
            problems.append(f"'{f['key']}' is too long")
    return problems


def validate_definition(db: Session, d: WorkflowDefinition) -> list[str]:
    p: list[str] = []
    fields = {f.get("key"): f for f in d.form_schema or []}
    if len(fields) != len(d.form_schema or []):
        p.append("form field keys must be unique")
    for f in d.form_schema or []:
        if not f.get("key") or not str(f["key"]).replace("_", "").isalnum():
            p.append("each form field needs a key (letters, digits, _)")
        if f.get("type", "text") not in FIELD_TYPES:
            p.append(f"field '{f.get('key')}': unknown type")
    if not d.stages:
        p.append("a workflow needs at least one stage")
    seen = set()
    units = {u.id: u for u in db.scalars(select(OrgUnit))}
    for i, s in enumerate(d.stages or []):
        k = s.get("key")
        if not k or k in seen:
            p.append(f"stage {i + 1}: key missing or duplicated")
        seen.add(k)
        u = units.get(s.get("unit_id"))
        if u is None or u.status != "active":
            p.append(f"stage '{k}': unit must be an active unit")
        elif u.independence == "judicial":
            p.append(f"stage '{k}': administrative workflows cannot route through a court")
        if int(s.get("sla_days") or 0) <= 0:
            p.append(f"stage '{k}': SLA must be at least one day")
        acts = s.get("actions") or []
        if "approve" not in acts or any(a not in ACTIONS for a in acts):
            p.append(f"stage '{k}': actions must include approve and only use {ACTIONS}")
        w = s.get("when")
        if w and (w.get("field") not in fields or w.get("op") not in OPS):
            p.append(f"stage '{k}': condition refers to unknown field or operator")
    if d.stages and d.stages[0].get("when"):
        p.append("the first stage cannot be conditional")
    for r in d.fee_rules or []:
        if _num(r.get("amount")) is None or _num(r.get("amount")) < 0:
            p.append("fee amounts must be non-negative numbers")
        pf = r.get("per_field")
        if pf and (pf not in fields or fields[pf].get("type") != "number"):
            p.append(f"fee per_field '{pf}' must be a number field")
    return p


def snapshot_of(d: WorkflowDefinition) -> dict:
    return {"definition_id": d.id, "key": d.key, "version": d.version, "name_ar": d.name_ar, "name_en": d.name_en,
            "category": d.category, "form_schema": d.form_schema, "stages": d.stages, "fee_rules": d.fee_rules,
            "required_attachments": d.required_attachments}


def stage_def(c: Case, key: str | None = None) -> dict:
    key = key or c.stage_key
    for s in c.snapshot["stages"]:
        if s["key"] == key:
            return s
    raise WorkflowError(f"stage '{key}' not in case definition")


def _enter(c: Case, key: str) -> None:
    s = stage_def(c, key)
    now = utcnow()
    c.stage_key = key
    c.stage_index = c.snapshot["route"].index(key)
    c.assigned_unit_id = s["unit_id"]
    c.stage_started_at = now
    c.stage_due_at = now + timedelta(days=int(s["sla_days"]))
    c.escalation_level = 0


def _ref(db: Session) -> str:
    year = utcnow().year
    n = (db.scalar(select(func.count()).select_from(Case)) or 0) + 1
    return f"CASE-{year}-{n:06d}-{secrets.token_hex(2).upper()}"


# ---------------------------------------------------------------- case lifecycle
def open_case(db: Session, d: WorkflowDefinition, *, applicant_name: str, form_data: dict, channel: str,
              applicant_contact: str | None = None, citizen_id: int | None = None, actor_user_id: int | None = None,
              district_id: int | None = None, lat: float | None = None, lng: float | None = None) -> Case:
    if d.status != "active":
        raise WorkflowError("this service is not currently accepting applications")
    problems = validate_form(d.form_schema or [], form_data)
    if problems:
        raise WorkflowError(problems, 422)
    snap = snapshot_of(d)
    snap["route"] = route_for(snap, form_data)
    total, lines = compute_fees(snap, form_data)
    snap["fee_lines"] = lines
    c = Case(ref=_ref(db), definition_id=d.id, snapshot=snap, applicant_citizen_id=citizen_id,
             applicant_name=applicant_name, applicant_contact=applicant_contact, form_data=form_data, channel=channel,
             status="submitted", fees_total=total, district_id=district_id)
    if lat is not None and lng is not None:
        c.geom = f"SRID=4326;POINT({lng} {lat})"
    _enter(c, snap["route"][0])
    db.add(c)
    db.flush()
    db.add(CaseEvent(case_id=c.id, actor_user_id=actor_user_id, actor_citizen_id=citizen_id, action="submit",
                     to_stage_key=c.stage_key, note=None))
    audit.record(db, actor=actor_user_id, action="case.open", entity_type="case", entity_id=c.id,
                 summary=f"Case {c.ref} opened ({d.key} v{d.version}) via {channel}",
                 data={"fees": str(total), "route": snap["route"]})
    notify(db, nearest_heads(db, c.assigned_unit_id), f"New case {c.ref}: {d.name_en}", link=f"/cases/{c.id}")
    return c


def stage_actors(db: Session, c: Case) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for e in db.scalars(select(CaseEvent).where(CaseEvent.case_id == c.id, CaseEvent.actor_user_id.is_not(None))):
        if e.action in ACTIONS and e.stage_key:
            out.setdefault(e.stage_key, set()).add(e.actor_user_id)
    return out


def allowed_actions(db: Session, c: Case, principal) -> list[str]:
    if c.status not in ("submitted", "in_review") or c.assigned_unit_id is None:
        return []
    if not principal.can("workflow.process", unit_id=c.assigned_unit_id):
        return []
    s = stage_def(c)
    if s.get("distinct_actor"):
        others = {u for k, us in stage_actors(db, c).items() if k != c.stage_key for u in us}
        if principal.id in others:
            return []
    return list(s.get("actions") or ["approve"])


def act(db: Session, c: Case, principal, action: str, note: str | None) -> Case:
    if action not in ACTIONS:
        raise WorkflowError(f"unknown action '{action}'", 422)
    if c.status not in ("submitted", "in_review"):
        raise WorkflowError(f"case is {c.status}; no action possible")
    if not principal.can("workflow.process", unit_id=c.assigned_unit_id):
        raise WorkflowError("this case is assigned to a unit outside your scope", 403)
    s = stage_def(c)
    if action not in (s.get("actions") or ["approve"]):
        raise WorkflowError(f"'{action}' is not allowed at stage '{c.stage_key}'", 422)
    if s.get("distinct_actor"):
        others = {u for k, us in stage_actors(db, c).items() if k != c.stage_key for u in us}
        if principal.id in others:
            raise WorkflowError("separation of duties: you already acted on an earlier stage of this case", 403)
    if action in ("return", "reject") and not (note and len(note.strip()) >= 5):
        raise WorkflowError("a reason (at least 5 characters) is required to return or reject", 422)
    from_key = c.stage_key
    to_key = None
    if action == "approve":
        have = {a.kind for a in db.scalars(select(CaseAttachment).where(CaseAttachment.case_id == c.id))}
        missing = [k for k in (s.get("required_attachments") or []) if k not in have]
        if missing:
            raise WorkflowError(f"missing required attachment(s): {', '.join(missing)}", 422)
        route = c.snapshot["route"]
        idx = route.index(c.stage_key)
        if idx + 1 < len(route):
            to_key = route[idx + 1]
            _enter(c, to_key)
            c.status = "in_review"
        else:
            if c.fees_total > c.fees_paid:
                raise WorkflowError(f"fees not fully paid ({c.fees_paid} of {c.fees_total}); final approval is blocked", 409)
            c.status, c.closed_at, c.decision_note = "approved", utcnow(), note
            c.stage_due_at = None
    elif action == "return":
        c.status = "returned"
        c.stage_due_at = None  # the clock stops while the applicant corrects
    else:
        c.status, c.closed_at, c.decision_note, c.stage_due_at = "rejected", utcnow(), note, None
    db.add(CaseEvent(case_id=c.id, actor_user_id=principal.id, action=action, stage_key=from_key, to_stage_key=to_key,
                     note=note))
    audit.record(db, actor=principal, action=f"case.{action}", entity_type="case", entity_id=c.id,
                 summary=f"{c.ref}: {action} at stage {from_key}" + (f" -> {to_key}" if to_key else ""),
                 data={"status": c.status}, ip=principal.ip)
    if to_key:
        notify(db, nearest_heads(db, c.assigned_unit_id), f"Case {c.ref} arrived at your unit", link=f"/cases/{c.id}")
    return c


def resubmit(db: Session, c: Case, form_data: dict | None, *, citizen_id: int | None = None,
             actor_user_id: int | None = None, note: str | None = None) -> Case:
    if c.status != "returned":
        raise WorkflowError("only returned cases can be resubmitted")
    if form_data is not None:
        problems = validate_form(c.snapshot["form_schema"], form_data)
        if problems:
            raise WorkflowError(problems, 422)
        c.form_data = form_data
        # conditions may change the route; keep the case at its current stage if it is still on the route
        route = route_for(c.snapshot, form_data)
        snap = dict(c.snapshot)
        snap["route"] = route
        total, lines = compute_fees(snap, form_data)
        snap["fee_lines"] = lines
        c.snapshot = snap
        c.fees_total = total
    stay = c.stage_key if c.stage_key in c.snapshot["route"] else c.snapshot["route"][0]
    _enter(c, stay)
    c.status = "in_review"
    db.add(CaseEvent(case_id=c.id, actor_user_id=actor_user_id, actor_citizen_id=citizen_id, action="resubmit",
                     stage_key=c.stage_key, note=note))
    audit.record(db, actor=actor_user_id, action="case.resubmit", entity_type="case", entity_id=c.id,
                 summary=f"{c.ref} resubmitted")
    return c


def cancel(db: Session, c: Case, *, citizen_id: int | None = None, actor=None, note: str | None = None) -> Case:
    if c.status not in OPEN_CASE:
        raise WorkflowError(f"case is {c.status}")
    c.status, c.closed_at, c.stage_due_at = "cancelled", utcnow(), None
    db.add(CaseEvent(case_id=c.id, actor_user_id=getattr(actor, "id", None), actor_citizen_id=citizen_id,
                     action="cancel", stage_key=c.stage_key, note=note))
    audit.record(db, actor=actor, action="case.cancel", entity_type="case", entity_id=c.id, summary=f"{c.ref} cancelled")
    return c


def escalate_overdue(db: Session) -> int:
    """Raise the escalation level of cases past their stage SLA and notify the responsible heads.
    Level 1 notifies the unit's head, each further level the next head up the hierarchy."""
    from app.core.authz import OrgIndex
    now = utcnow()
    org = OrgIndex.load(db)
    n = 0
    rows = db.scalars(select(Case).where(Case.status.in_(("submitted", "in_review")), Case.stage_due_at < now,
                                         Case.escalation_level < MAX_ESCALATION)).all()
    for c in rows:
        s = stage_def(c)
        overdue_days = (now - c.stage_due_at).days
        level = min(MAX_ESCALATION, 1 + overdue_days // max(1, int(s["sla_days"])))
        if level <= c.escalation_level:
            continue
        c.escalation_level = level
        chain = [c.assigned_unit_id, *org.ancestors(c.assigned_unit_id)]
        target = chain[min(level - 1, len(chain) - 1)]
        heads = nearest_heads(db, target, org)
        notify(db, heads, f"Escalation L{level}: case {c.ref} is overdue at stage {c.stage_key}", link=f"/cases/{c.id}")
        db.add(CaseEvent(case_id=c.id, action="escalate", stage_key=c.stage_key, visible_to_applicant=False,
                         note=f"level {level}, {overdue_days} day(s) overdue"))
        n += 1
    if n:
        audit.record(db, action="case.escalate", summary=f"{n} overdue case(s) escalated", data={"count": n})
    return n
