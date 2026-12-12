"""Institutional memory services: handover briefs, entity timelines, search."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core import audit
from app.core.models import AuditEvent, User
from app.db import jsonable, utcnow
from app.finance.models import BudgetLine
from app.hr.models import Employee
from app.memory.models import Decision, DecisionLink, Directive, HandoverBrief, Lesson
from app.ops.models import Incident, ServiceRequest
from app.org.models import OrgUnit, OrgUnitHistory
from app.projects.models import Project
from app.restructuring.models import RestructuringPlan


def _name(db: Session, uid: int | None) -> str | None:
    if uid is None:
        return None
    u = db.get(User, uid)
    return u.full_name if u else None


def decision_brief(d: Decision) -> dict:
    return {"id": d.id, "ref": d.ref, "title": d.title, "kind": d.kind, "status": d.status,
            "decided_at": d.decided_at, "review_date": d.review_date, "decision_text": d.decision_text,
            "rationale": d.rationale, "expected_outcomes": d.expected_outcomes,
            "outcomes": [{"metric": o.metric, "expected": o.expected, "actual": o.actual,
                          "assessment": o.assessment, "at": o.at} for o in d.outcomes]}


def unit_decisions(db: Session, unit_ids: set[int]) -> list[Decision]:
    return db.scalars(select(Decision).join(DecisionLink).where(
        DecisionLink.entity_type == "org_unit", DecisionLink.entity_id.in_(unit_ids))
        .order_by(Decision.decided_at.desc().nullslast()).distinct()).all()


def lineage_units(db: Session, unit_id: int) -> set[int]:
    """The unit plus every unit merged into it (its institutional predecessors)."""
    ids, frontier = {unit_id}, [unit_id]
    while frontier:
        preds = db.scalars(select(OrgUnit.id).where(OrgUnit.successor_unit_id.in_(frontier))).all()
        frontier = [p for p in preds if p not in ids]
        ids.update(frontier)
    return ids


def generate_handover(db: Session, unit_id: int, *, outgoing_user_id: int | None, incoming_user_id: int | None,
                      actor, trigger: str = "manual") -> HandoverBrief:
    """Snapshot everything a new head needs so the unit doesn't start from zero."""
    from app.core.authz import OrgIndex
    unit = db.get(OrgUnit, unit_id)
    org = OrgIndex.load(db)
    subtree = {unit_id} | {u for u in org.descendants(unit_id) if org.status.get(u) == "active"}
    family = set().union(*(lineage_units(db, u) for u in subtree))
    today = date.today()
    decisions = unit_decisions(db, family)
    pending_review = [d for d in decisions if d.status == "approved" and d.review_date and d.review_date <= today + timedelta(days=90)
                      and not d.outcomes]
    directives = db.scalars(select(Directive).where(Directive.unit_id.in_(subtree),
                                                    Directive.status.in_(("open", "in_progress")))
                            .order_by(Directive.due_date)).all()
    projects = db.scalars(select(Project).where(Project.unit_id.in_(subtree),
                                                Project.status.in_(("planned", "in_progress", "on_hold")))).all()
    year = db.scalar(select(func.max(BudgetLine.year)))
    alloc, spent = db.execute(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out), func.sum(BudgetLine.spent))
                              .where(BudgetLine.unit_id.in_(subtree), BudgetLine.year == year)).one()
    history = db.scalars(select(OrgUnitHistory).where(OrgUnitHistory.unit_id.in_(family))
                         .order_by(OrgUnitHistory.at.desc()).limit(20)).all()
    lessons = db.scalars(select(Lesson).where(Lesson.entity_type == "org_unit", Lesson.entity_id.in_(family))
                         .order_by(Lesson.created_at.desc()).limit(10)).all()
    open_requests = db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.unit_id.in_(subtree), ServiceRequest.status.in_(("open", "in_progress")))) or 0
    overdue_requests = db.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.unit_id.in_(subtree), ServiceRequest.status.in_(("open", "in_progress")),
        ServiceRequest.due_at < utcnow())) or 0
    incidents = db.scalars(select(Incident).where(Incident.lead_unit_id.in_(subtree), Incident.status != "resolved")).all()
    headcount = db.scalar(select(func.count()).select_from(Employee).where(
        Employee.unit_id.in_(subtree), Employee.status == "active")) or 0
    content = {
        "unit": {"id": unit.id, "code": unit.code, "name_ar": unit.name_ar, "name_en": unit.name_en,
                 "mandate": unit.mandate, "sub_units": len(subtree) - 1,
                 "predecessor_unit_ids": sorted(family - subtree)},
        "people": {"outgoing": _name(db, outgoing_user_id), "incoming": _name(db, incoming_user_id),
                   "headcount": headcount},
        "budget": {"year": year, "allocated": str(alloc or Decimal(0)), "spent": str(spent or Decimal(0)),
                   "execution_rate": round(float(spent / alloc), 3) if alloc else None},
        "open_directives": [{"id": d.id, "ref": d.ref, "text": d.text, "due_date": d.due_date, "status": d.status,
                             "progress": d.progress, "overdue": d.is_overdue} for d in directives],
        "decisions_needing_review": [decision_brief(d) for d in pending_review],
        "recent_decisions": [decision_brief(d) for d in decisions[:15]],
        "active_projects": [{"id": x.id, "code": x.code, "name_ar": x.name_ar, "name_en": x.name_en,
                             "progress": float(x.progress), "planned_progress": float(x.planned_progress),
                             "forecast_end": x.forecast_end, "planned_end": x.planned_end,
                             "delayed": x.schedule_gap >= 10} for x in projects],
        "services": {"open_requests": open_requests, "overdue_requests": overdue_requests},
        "active_incidents": [{"id": i.id, "ref": i.ref, "title": i.title, "severity": i.severity} for i in incidents],
        "structural_history": [{"at": h.at, "change": h.change_type, "unit_id": h.unit_id, "plan_id": h.plan_id,
                                "justification": h.justification} for h in history],
        "lessons": [{"id": le.id, "title": le.title, "body": le.body} for le in lessons],
        "sources": ["decisions", "directives", "projects", "budget_lines", "org_unit_history", "lessons",
                    "service_requests", "incidents", "employees"],
    }
    brief = HandoverBrief(unit_id=unit_id, outgoing_user_id=outgoing_user_id, incoming_user_id=incoming_user_id,
                          trigger=trigger, generated_by=getattr(actor, "id", None), content=jsonable(content))
    db.add(brief)
    db.flush()
    audit.record(db, actor=actor, action="memory.handover", entity_type="org_unit", entity_id=unit_id,
                 summary=f"Handover brief generated for {unit.code} ({trigger})", data={"brief_id": brief.id})
    return brief


def timeline(db: Session, entity_type: str, entity_id: int, limit: int = 200) -> list[dict]:
    """Merge structural changes, decisions, directives, plans and audit events touching one entity."""
    items: list[dict] = []
    if entity_type == "org_unit":
        family = lineage_units(db, entity_id)
        for h in db.scalars(select(OrgUnitHistory).where(OrgUnitHistory.unit_id.in_(family))):
            items.append({"at": h.at, "kind": "structure", "title": h.change_type, "detail": h.justification,
                          "ref": {"plan_id": h.plan_id, "unit_id": h.unit_id}})
        for d in unit_decisions(db, family):
            if d.decided_at:
                items.append({"at": d.decided_at, "kind": "decision", "title": d.title, "detail": d.decision_text,
                              "ref": {"decision_id": d.id, "ref": d.ref, "status": d.status}})
            for o in d.outcomes:
                items.append({"at": o.at, "kind": "outcome", "title": f"{d.ref}: {o.metric}",
                              "detail": f"expected {o.expected}, actual {o.actual} ({o.assessment})",
                              "ref": {"decision_id": d.id}})
        for x in db.scalars(select(Directive).where(Directive.unit_id.in_(family))):
            items.append({"at": x.issued_at, "kind": "directive", "title": x.ref, "detail": x.text,
                          "ref": {"directive_id": x.id, "status": x.status}})
        for pl in db.scalars(select(RestructuringPlan).where(RestructuringPlan.status == "executed")):
            touched = {o.params.get(k) for o in pl.operations for k in ("unit_id", "target_id")} | {
                s for o in pl.operations for s in o.params.get("source_ids", [])}
            if touched & family and pl.executed_at:
                items.append({"at": pl.executed_at, "kind": "plan", "title": f"{pl.ref}: {pl.title}",
                              "detail": pl.justification, "ref": {"plan_id": pl.id}})
    elif entity_type in ("project", "company", "district"):
        for d in db.scalars(select(Decision).join(DecisionLink).where(
                DecisionLink.entity_type == entity_type, DecisionLink.entity_id == entity_id)):
            if d.decided_at:
                items.append({"at": d.decided_at, "kind": "decision", "title": d.title, "detail": d.decision_text,
                              "ref": {"decision_id": d.id, "ref": d.ref}})
    for e in db.scalars(select(AuditEvent).where(AuditEvent.entity_type == entity_type,
                                                 AuditEvent.entity_id == str(entity_id),
                                                 AuditEvent.sensitivity == "normal")
                        .order_by(AuditEvent.id.desc()).limit(100)):
        items.append({"at": e.at, "kind": "audit", "title": e.action, "detail": e.summary,
                      "ref": {"audit_id": e.id, "actor": e.actor_name}})
    items.sort(key=lambda x: x["at"], reverse=True)
    return items[:limit]


def search(db: Session, q: str, limit: int = 30) -> list[dict]:
    """Full-text search (PostgreSQL) across decisions, lessons and directives; ILIKE fallback for partial words."""
    q = q.strip()
    if not q:
        return []
    ts = func.plainto_tsquery(text("'simple'"), q)
    like = f"%{q}%"
    out: list[dict] = []
    for d in db.scalars(select(Decision).where(or_(Decision.search.op("@@")(ts), Decision.title.ilike(like),
                                                   Decision.context.ilike(like), Decision.decision_text.ilike(like)))
                        .order_by(func.ts_rank(Decision.search, ts).desc()).limit(limit)):
        out.append({"type": "decision", "id": d.id, "ref": d.ref, "title": d.title, "status": d.status,
                    "snippet": (d.decision_text or "")[:300], "date": d.decided_at, "outcomes": len(d.outcomes)})
    for le in db.scalars(select(Lesson).where(or_(Lesson.search.op("@@")(ts), Lesson.title.ilike(like),
                                                  Lesson.body.ilike(like))).limit(limit)):
        out.append({"type": "lesson", "id": le.id, "title": le.title, "snippet": le.body[:300], "date": le.created_at})
    for x in db.scalars(select(Directive).where(Directive.text.ilike(like)).limit(limit)):
        out.append({"type": "directive", "id": x.id, "ref": x.ref, "title": x.text[:120], "status": x.status,
                    "snippet": x.text[:300], "date": x.issued_at})
    return out[:limit]
