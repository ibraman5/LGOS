"""Restructuring engine.

One executor applies a plan's operations to the database and reports every consequence. Preview runs the
same executor inside a SAVEPOINT and rolls it back, so what the approver sees is exactly what execution
does. Execution runs it for real in one transaction and commits only if every integrity check passes.

What an operation carries along with the structure:
  budget lines (effective year onwards; unspent allocation transferred with lineage), positions,
  employees (with employment history), role assignments (re-scoped or revoked), service types and open
  requests, projects, open directives, facilities, violations, incidents, company supervision,
  users' home units, and the three parent links of child units.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.companies.models import Company
from app.core.models import RoleAssignment, User
from app.db import utcnow
from app.finance.models import BudgetLine
from app.hr.models import Employee, EmploymentHistory, LeaveRequest, Position, Vacancy
from app.judiciary.models import CourtCase
from app.memory.models import Directive
from app.ops.models import Facility, Incident, ServiceRequest, ServiceType, Violation
from app.org.models import OrgUnit, OrgUnitHistory, OrgUnitType, unit_snapshot
from app.oversight.models import AuditFinding
from app.portal.models import AppointmentSlot
from app.procurement.models import Asset, Commitment, Contract, PurchaseRequest
from app.projects.models import Project
from app.restructuring.models import RestructuringPlan
from app.workflow.models import OPEN_CASE, Case, WorkflowDefinition

CENT = Decimal("0.01")
OP_TYPES = ("create_unit", "rename_unit", "move_unit", "detach_to_head", "merge_units", "split_unit",
            "convert_to_authority", "convert_to_company", "archive_unit")


class PlanError(Exception):
    """A plan cannot be applied as written. `problems` is shown to the user."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Report:
    operations: list[dict] = field(default_factory=list)
    budget_transfers: list[dict] = field(default_factory=list)
    employees_moved: list[dict] = field(default_factory=list)
    positions_moved: int = 0
    assignments_changed: list[dict] = field(default_factory=list)
    reassigned: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    units_created: list[dict] = field(default_factory=list)
    units_archived: list[dict] = field(default_factory=list)
    companies_created: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    invariants: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        moved_by_target: dict[str, int] = defaultdict(int)
        for e in self.employees_moved:
            moved_by_target[str(e["to"])] += 1
        return {
            "operations": self.operations,
            "summary": {
                "units_created": len(self.units_created), "units_archived": len(self.units_archived),
                "companies_created": len(self.companies_created),
                "budget_lines_transferred": len(self.budget_transfers),
                "budget_amount_transferred": str(sum((Decimal(t["amount"]) for t in self.budget_transfers), Decimal(0))),
                "employees_moved": len(self.employees_moved), "positions_moved": self.positions_moved,
                "assignments_changed": len(self.assignments_changed),
                "records_reassigned": dict(self.reassigned),
            },
            "units_created": self.units_created, "units_archived": self.units_archived,
            "companies_created": self.companies_created, "budget_transfers": self.budget_transfers,
            "employees_moved_by_target": dict(moved_by_target),
            "employees_moved": self.employees_moved[:500],
            "assignments_changed": self.assignments_changed, "warnings": self.warnings,
            "invariants": self.invariants,
        }


# ---------------------------------------------------------------- integrity checks
def budget_totals(db: Session) -> dict[int, Decimal]:
    rows = db.execute(select(BudgetLine.year, func.sum(BudgetLine.allocated - BudgetLine.transferred_out))
                      .group_by(BudgetLine.year)).all()
    return {y: (t or Decimal(0)).quantize(CENT) for y, t in rows}


def headcount(db: Session) -> dict[str, int]:
    rows = db.execute(select(Employee.status, func.count()).group_by(Employee.status)).all()
    return {s: n for s, n in rows}


def structural_problems(db: Session) -> list[str]:
    units = {u.id: u for u in db.scalars(select(OrgUnit))}
    types = {t.key: t for t in db.scalars(select(OrgUnitType))}
    problems: list[str] = []
    for rel in ("admin_parent_id", "financial_parent_id", "oversight_parent_id"):
        for u in units.values():
            seen, cur = {u.id}, getattr(u, rel)
            while cur is not None:
                if cur in seen:
                    problems.append(f"cycle in {rel} at unit {u.code}")
                    break
                seen.add(cur)
                cur = getattr(units[cur], rel) if cur in units else None
    for u in units.values():
        if u.status != "active":
            continue
        for rel in ("admin_parent_id", "financial_parent_id", "oversight_parent_id"):
            pid = getattr(u, rel)
            if pid is not None and units.get(pid) and units[pid].status == "archived":
                problems.append(f"{u.code}: {rel} points to archived unit {units[pid].code}")
        if u.independence == "judicial" and u.admin_parent_id is not None and units[u.admin_parent_id].independence != "judicial":
            problems.append(f"{u.code}: a judicial body cannot report to an executive unit")
        if u.independence == "oversight" and u.admin_parent_id is not None:
            parent = units[u.admin_parent_id]
            if parent.independence != "oversight" and types[parent.type_key].kind != "council":
                problems.append(f"{u.code}: an oversight body may report only to a council or another oversight body")
    archived = [uid for uid, u in units.items() if u.status == "archived"]
    if archived:
        n = db.scalar(select(func.count()).select_from(Employee).where(
            Employee.unit_id.in_(archived), Employee.status == "active"))
        if n:
            problems.append(f"{n} active employee(s) remain in archived units")
        n = db.scalar(select(func.count()).select_from(BudgetLine).where(
            BudgetLine.unit_id.in_(archived), BudgetLine.status == "active"))
        if n:
            problems.append(f"{n} active budget line(s) remain on archived units")
        n = db.scalar(select(func.count()).select_from(RoleAssignment).where(
            RoleAssignment.scope_unit_id.in_(archived), RoleAssignment.revoked_at.is_(None)))
        if n:
            problems.append(f"{n} active role assignment(s) still scoped to archived units")
        n = db.scalar(select(func.count()).select_from(Position).where(
            Position.unit_id.in_(archived), Position.status.in_(("filled", "vacant"))))
        if n:
            problems.append(f"{n} open position(s) remain in archived units")
        for d in db.scalars(select(WorkflowDefinition).where(WorkflowDefinition.status == "active")):
            if any(st.get("unit_id") in archived for st in d.stages or []):
                problems.append(f"workflow {d.key} routes a stage to an archived unit")
        n = db.scalar(select(func.count()).select_from(Case).where(Case.assigned_unit_id.in_(archived), Case.status.in_(OPEN_CASE)))
        if n:
            problems.append(f"{n} open case(s) assigned to archived units")
        n = db.scalar(select(func.count()).select_from(Contract).where(Contract.unit_id.in_(archived), Contract.status == "active"))
        if n:
            problems.append(f"{n} active contract(s) remain on archived units")
    return problems


# ---------------------------------------------------------------- executor
class Executor:
    def __init__(self, db: Session, plan: RestructuringPlan, actor_id: int, approved_by: int | None):
        self.db = db
        self.plan = plan
        self.actor_id = actor_id
        self.approved_by = approved_by
        self.year = plan.effective_year
        self.report = Report()
        self.new_ids: dict[str, int] = {}  # "new:CODE" -> id

    # -- helpers
    def uid(self, ref: Any, field_name: str = "unit_id") -> int:
        if isinstance(ref, int):
            if self.db.get(OrgUnit, ref) is None:
                raise PlanError([f"{field_name}: unit {ref} does not exist"])
            return ref
        if isinstance(ref, str) and ref.startswith("new:"):
            if ref not in self.new_ids:
                raise PlanError([f"{field_name}: {ref} is used before it is created"])
            return self.new_ids[ref]
        if isinstance(ref, str) and ref.isdigit():
            return self.uid(int(ref), field_name)
        raise PlanError([f"{field_name}: invalid unit reference {ref!r}"])

    def unit(self, ref: Any, field_name: str = "unit_id", must_be_active: bool = True) -> OrgUnit:
        u = self.db.get(OrgUnit, self.uid(ref, field_name))
        if must_be_active and u.status != "active":
            raise PlanError([f"{field_name}: unit {u.code} is {u.status}"])
        if self._protected_judicial(u):
            raise PlanError([f"{u.code} belongs to the judiciary; executive restructuring cannot change it"])
        return u

    def _protected_judicial(self, u: OrgUnit) -> bool:
        cur: OrgUnit | None = u
        seen = set()
        while cur is not None and cur.id not in seen:
            if cur.independence == "judicial":
                return True
            seen.add(cur.id)
            cur = self.db.get(OrgUnit, cur.admin_parent_id) if cur.admin_parent_id else None
        return False

    def history(self, u: OrgUnit, change: str, before: dict) -> None:
        self.db.add(OrgUnitHistory(unit_id=u.id, change_type=change, before=before, after=unit_snapshot(u),
                                   plan_id=self.plan.id, actor_id=self.actor_id, approved_by=self.approved_by,
                                   justification=self.plan.justification))

    def head_unit(self) -> OrgUnit:
        roots = self.db.scalars(select(OrgUnit).join(OrgUnitType).where(
            OrgUnit.admin_parent_id.is_(None), OrgUnit.status == "active",
            OrgUnitType.kind == "executive_office")).all()
        if len(roots) != 1:
            raise PlanError(["exactly one active top-level executive office (head of government) is required"])
        return roots[0]

    # -- moving things that hang off a unit
    def transfer_budget(self, src: OrgUnit, dst: OrgUnit, share: Decimal = Decimal(1), *, company: Company | None = None,
                        category: str | None = None, reason: str) -> None:
        lines = self.db.scalars(select(BudgetLine).where(
            BudgetLine.unit_id == src.id, BudgetLine.status == "active", BudgetLine.year >= self.year)).all()
        for line in lines:
            tracked = self.db.scalar(select(func.coalesce(func.sum(Commitment.open_amount), 0)).where(
                Commitment.budget_line_id == line.id, Commitment.status == "open")) or Decimal(0)
            remaining = (line.allocated - line.transferred_out - line.spent).quantize(CENT)
            amount = (remaining * share).quantize(CENT, rounding=ROUND_HALF_UP)
            if amount <= 0 and share == 1:
                line.status, line.closed_reason, line.closed_at, line.plan_id = "closed", reason, utcnow(), self.plan.id
                continue
            new = BudgetLine(year=line.year, unit_id=dst.id, category=category or line.category, allocated=amount,
                             committed=((line.committed - tracked) * share).quantize(CENT), spent=Decimal(0),
                             source_line_id=line.id, plan_id=self.plan.id,
                             company_id=company.id if company else None)
            self.db.add(new)
            line.transferred_out = (line.transferred_out + amount).quantize(CENT)
            if share == 1:
                line.status, line.closed_reason, line.closed_at = "closed", reason, utcnow()
                line.plan_id = self.plan.id
            self.db.flush()
            self.report.budget_transfers.append({
                "from_line": line.id, "to_line": new.id, "year": line.year, "category": new.category,
                "from_unit": src.code, "to_unit": dst.code, "amount": str(amount), "share": str(share)})

    def move_people(self, src: OrgUnit, dst: OrgUnit, *, position_ids: set[int] | None = None, reason: str) -> None:
        q = select(Position).where(Position.unit_id == src.id, Position.status.in_(("filled", "vacant", "frozen")))
        if position_ids is not None:
            q = q.where(Position.id.in_(position_ids))
        for pos in self.db.scalars(q).all():
            if pos.is_head and src.id != dst.id:
                existing_head = self.db.scalar(select(Position).where(
                    Position.unit_id == dst.id, Position.is_head.is_(True), Position.status != "abolished"))
                if existing_head is not None:
                    pos.is_head = False
                    self.report.warnings.append(
                        f"Duplicate leadership: head position '{pos.title_en}' of {src.code} moves to {dst.code}, which "
                        f"already has a head. It is kept as a management position for HR to decide.")
            pos.unit_id = dst.id
            self.report.positions_moved += 1
            for emp in self.db.scalars(select(Employee).where(Employee.position_id == pos.id,
                                                              Employee.status == "active")):
                self._move_employee(emp, src, dst, reason)
        if position_ids is None:  # staff without a position record
            for emp in self.db.scalars(select(Employee).where(Employee.unit_id == src.id, Employee.status == "active")):
                self._move_employee(emp, src, dst, reason)

    def _move_employee(self, emp: Employee, src: OrgUnit, dst: OrgUnit, reason: str) -> None:
        if emp.unit_id == dst.id:
            return
        self.db.add(EmploymentHistory(employee_id=emp.id, from_unit_id=emp.unit_id, to_unit_id=dst.id,
                                      from_position_id=emp.position_id, to_position_id=emp.position_id,
                                      reason=reason, plan_id=self.plan.id))
        self.report.employees_moved.append({"employee_id": emp.id, "from": src.code, "to": dst.code})
        emp.unit_id = dst.id

    def repoint_records(self, src: OrgUnit, dst: OrgUnit) -> None:
        moves = [
            ("service_types", ServiceType, ServiceType.owning_unit_id, None),
            ("open_service_requests", ServiceRequest, ServiceRequest.unit_id, ServiceRequest.status.in_(("open", "in_progress"))),
            ("projects", Project, Project.unit_id, Project.status.in_(("planned", "in_progress", "on_hold"))),
            ("open_directives", Directive, Directive.unit_id, Directive.status.in_(("open", "in_progress"))),
            ("facilities", Facility, Facility.unit_id, None),
            ("open_violations", Violation, Violation.unit_id, Violation.status.in_(("open", "confirmed"))),
            ("active_incidents", Incident, Incident.lead_unit_id, Incident.status != "resolved"),
            ("supervised_companies", Company, Company.supervising_unit_id, None),
            ("users_home_unit", User, User.home_unit_id, None),
            # phase 2 records follow the unit too
            ("open_cases", Case, Case.assigned_unit_id, Case.status.in_(OPEN_CASE)),
            ("workflows_owned", WorkflowDefinition, WorkflowDefinition.owning_unit_id, WorkflowDefinition.status != "retired"),
            ("pending_leave", LeaveRequest, LeaveRequest.unit_id, LeaveRequest.status == "pending"),
            ("open_vacancies", Vacancy, Vacancy.unit_id, Vacancy.status == "open"),
            ("open_purchase_requests", PurchaseRequest, PurchaseRequest.unit_id,
             PurchaseRequest.status.in_(("draft", "submitted", "approved", "tendering"))),
            ("active_contracts", Contract, Contract.unit_id, Contract.status == "active"),
            ("assets", Asset, Asset.unit_id, Asset.status != "disposed"),
            ("appointment_slots", AppointmentSlot, AppointmentSlot.unit_id, None),
            ("findings_as_subject", AuditFinding, AuditFinding.subject_unit_id, AuditFinding.status != "closed"),
            ("court_cases_as_respondent", CourtCase, CourtCase.respondent_unit_id, CourtCase.status.in_(("filed", "scheduled", "in_session"))),
        ]
        for label, model, col, extra in moves:
            stmt = update(model).where(col == src.id)
            if extra is not None:
                stmt = stmt.where(extra)
            n = self.db.execute(stmt.values({col.key: dst.id}).execution_options(synchronize_session=False)).rowcount
            if n:
                self.report.reassigned[label] += n
        self.repoint_workflow_stages(src, dst)

    def repoint_workflow_stages(self, src: OrgUnit, dst: OrgUnit) -> None:
        """Stage routing lives in JSON: rewrite it in live workflow definitions and in the frozen snapshots of open
        cases, so nothing is routed to a unit that no longer exists. Contracts with the applicant don't change."""
        def fix(stages: list) -> tuple[list, int]:
            out, n = [], 0
            for st in stages:
                if st.get("unit_id") == src.id:
                    st = {**st, "unit_id": dst.id}
                    n += 1
                out.append(st)
            return out, n
        for d in self.db.scalars(select(WorkflowDefinition).where(WorkflowDefinition.status != "retired")):
            new, n = fix(d.stages or [])
            if n:
                d.stages = new
                self.report.reassigned["workflow_stages"] += n
        for c in self.db.scalars(select(Case).where(Case.status.in_(OPEN_CASE))):
            new, n = fix(c.snapshot.get("stages", []))
            if n:
                c.snapshot = {**c.snapshot, "stages": new}
                self.report.reassigned["open_case_routes"] += 1

    def rehome_commitments(self) -> None:
        """Open commitments (approved purchases, active contracts) on lines closed by this plan move to the successor
        line of the unit that now owns the purchase/contract, together with the reserved amount."""
        self.db.flush()
        rows = self.db.execute(select(Commitment, BudgetLine).join(BudgetLine, BudgetLine.id == Commitment.budget_line_id)
                               .where(Commitment.status == "open", BudgetLine.status == "closed")).all()
        for com, old in rows:
            owner = self.db.get(Contract if com.source_type == "contract" else PurchaseRequest, com.source_id)
            if owner is None:
                continue
            succ = self.db.scalars(select(BudgetLine).where(BudgetLine.source_line_id == old.id, BudgetLine.status == "active")
                                   .order_by((BudgetLine.unit_id == owner.unit_id).desc(), BudgetLine.id)).first()
            if succ is None:
                continue
            old.committed -= com.open_amount
            succ.committed += com.open_amount
            com.budget_line_id = succ.id
            owner.budget_line_id = succ.id
            if owner.unit_id != succ.unit_id:
                owner.unit_id = succ.unit_id
            self.report.reassigned["commitments_rehomed"] += 1

    def reparent_children(self, src: OrgUnit, dst: OrgUnit) -> None:
        for rel in ("admin_parent_id", "financial_parent_id", "oversight_parent_id"):
            col = getattr(OrgUnit, rel)
            for child in self.db.scalars(select(OrgUnit).where(col == src.id, OrgUnit.status == "active")).all():
                before = unit_snapshot(child)
                setattr(child, rel, dst.id)
                self.history(child, f"reparent:{rel}", before)
                self.report.reassigned[f"child_units_{rel}"] += 1

    def rescope_assignments(self, src: OrgUnit, dst: OrgUnit | None, *, reason: str) -> None:
        for a in self.db.scalars(select(RoleAssignment).where(RoleAssignment.scope_unit_id == src.id,
                                                              RoleAssignment.revoked_at.is_(None))).all():
            if dst is None:
                a.revoked_at, a.reason = utcnow(), f"unit {src.code} {reason}"
                self.report.assignments_changed.append({"assignment_id": a.id, "user_id": a.user_id,
                                                        "action": "revoked", "from": src.code})
                continue
            if a.is_unit_head:
                head_exists = self.db.scalar(select(RoleAssignment).where(
                    RoleAssignment.scope_unit_id == dst.id, RoleAssignment.is_unit_head.is_(True),
                    RoleAssignment.revoked_at.is_(None)))
                if head_exists:
                    a.is_unit_head = False
                    self.report.warnings.append(
                        f"User {a.user_id} was head of {src.code}; {dst.code} already has a head, so the "
                        f"assignment continues without head status.")
            a.scope_unit_id = dst.id
            self.report.assignments_changed.append({"assignment_id": a.id, "user_id": a.user_id,
                                                    "action": "rescoped", "from": src.code, "to": dst.code})

    def archive(self, u: OrgUnit, *, successor: OrgUnit | None = None, company: Company | None = None) -> None:
        before = unit_snapshot(u)
        u.status = "archived"
        u.dissolved_on = date.today()
        u.successor_unit_id = successor.id if successor else None
        u.successor_company_id = company.id if company else None
        self.history(u, "archive", before)
        self.report.units_archived.append({"id": u.id, "code": u.code,
                                           "successor": successor.code if successor else None,
                                           "successor_company": company.name_en if company else None})

    # -- operations
    def op_create_unit(self, p: dict) -> dict:
        code = p.get("code")
        if not code or self.db.scalar(select(OrgUnit).where(OrgUnit.code == code)):
            raise PlanError([f"create_unit: code {code!r} missing or already used"])
        if not self.db.get(OrgUnitType, p.get("type_key", "")):
            raise PlanError([f"create_unit: unknown type {p.get('type_key')!r}"])
        if p.get("independence", "none") == "judicial":
            raise PlanError(["create_unit: judicial bodies are created through the judiciary module, not executive plans"])
        admin_parent = self.uid(p["admin_parent_id"], "admin_parent_id") if p.get("admin_parent_id") is not None else None
        u = OrgUnit(code=code, name_ar=p["name_ar"], name_en=p["name_en"], type_key=p["type_key"],
                    admin_parent_id=admin_parent,
                    financial_parent_id=self.uid(p["financial_parent_id"]) if p.get("financial_parent_id") else admin_parent,
                    oversight_parent_id=self.uid(p["oversight_parent_id"]) if p.get("oversight_parent_id") else None,
                    independence=p.get("independence", "none"), mandate=p.get("mandate"),
                    established_on=date.today())
        self.db.add(u)
        self.db.flush()
        self.new_ids[f"new:{code}"] = u.id
        self.history(u, "create", {})
        self.report.units_created.append({"id": u.id, "code": u.code, "name_en": u.name_en, "name_ar": u.name_ar})
        return {"created": u.code}

    def op_rename_unit(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        before = unit_snapshot(u)
        u.name_ar, u.name_en = p.get("name_ar", u.name_ar), p.get("name_en", u.name_en)
        if p.get("code") and p["code"] != u.code:
            if self.db.scalar(select(OrgUnit).where(OrgUnit.code == p["code"])):
                raise PlanError([f"rename_unit: code {p['code']} already used"])
            u.code = p["code"]
        self.history(u, "rename", before)
        return {"unit": u.code}

    def op_move_unit(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        before = unit_snapshot(u)
        changed = []
        for rel in ("admin_parent_id", "financial_parent_id", "oversight_parent_id"):
            if rel in p:
                new_parent = None if p[rel] is None else self.unit(p[rel], rel).id
                if new_parent == u.id:
                    raise PlanError([f"move_unit: {u.code} cannot be its own parent"])
                setattr(u, rel, new_parent)
                changed.append(rel)
        if not changed:
            raise PlanError(["move_unit: give at least one of admin_parent_id, financial_parent_id, oversight_parent_id"])
        self.history(u, "move", before)
        return {"unit": u.code, "changed": changed}

    def op_detach_to_head(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        head = self.head_unit()
        before = unit_snapshot(u)
        u.admin_parent_id = head.id
        if p.get("financial_too", False):
            u.financial_parent_id = head.id
        self.history(u, "detach_to_head", before)
        return {"unit": u.code, "now_reports_to": head.code}

    def op_merge_units(self, p: dict) -> dict:
        target = self.unit(p["target_id"], "target_id")
        sources = [self.unit(s, "source_ids") for s in p.get("source_ids", [])]
        if not sources:
            raise PlanError(["merge_units: source_ids is empty"])
        if target.id in {s.id for s in sources}:
            raise PlanError(["merge_units: target cannot also be a source"])
        for s in sources:
            reason = f"merged into {target.code} ({self.plan.ref})"
            self.reparent_children(s, target)
            self.transfer_budget(s, target, reason=reason)
            self.move_people(s, target, reason=reason)
            self.repoint_records(s, target)
            self.rescope_assignments(s, target, reason=reason)
            self.archive(s, successor=target)
        return {"target": target.code, "merged": [s.code for s in sources]}

    def op_split_unit(self, p: dict) -> dict:
        src = self.unit(p["unit_id"])
        parts = p.get("new_units") or []
        keep = bool(p.get("keep_original", False))
        if len(parts) < (1 if keep else 2):
            raise PlanError(["split_unit: need at least two parts (or one part plus keep_original)"])
        shares = [Decimal(str(x.get("share", 0))) for x in parts]
        total = sum(shares, Decimal(0))
        if any(s <= 0 for s in shares) or total > 1 or (not keep and total != 1):
            raise PlanError([f"split_unit: shares must be positive and sum to 1 (or ≤1 when keeping the original); got {total}"])
        created: list[OrgUnit] = []
        for part in parts:
            self.op_create_unit({"code": part["code"], "name_ar": part["name_ar"], "name_en": part["name_en"],
                                 "type_key": part.get("type_key", src.type_key),
                                 "admin_parent_id": part.get("admin_parent_id", src.admin_parent_id),
                                 "financial_parent_id": part.get("financial_parent_id", src.financial_parent_id),
                                 "oversight_parent_id": src.oversight_parent_id, "mandate": part.get("mandate")})
            created.append(self.db.get(OrgUnit, self.new_ids[f"new:{part['code']}"]))
        reason = f"split of {src.code} ({self.plan.ref})"
        # budget: each part takes its share of the remaining allocation; the last share takes rounding remainder
        lines = self.db.scalars(select(BudgetLine).where(BudgetLine.unit_id == src.id, BudgetLine.status == "active",
                                                         BudgetLine.year >= self.year)).all()
        for line in lines:
            tracked = self.db.scalar(select(func.coalesce(func.sum(Commitment.open_amount), 0)).where(
                Commitment.budget_line_id == line.id, Commitment.status == "open")) or Decimal(0)
            remaining = (line.allocated - line.transferred_out - line.spent).quantize(CENT)
            given = Decimal(0)
            for i, (dst, share) in enumerate(zip(created, shares, strict=True)):
                last = i == len(created) - 1 and not keep
                amount = (remaining - given) if last else (remaining * share).quantize(CENT, rounding=ROUND_HALF_UP)
                given += amount
                if amount <= 0:
                    continue
                new = BudgetLine(year=line.year, unit_id=dst.id, category=line.category, allocated=amount,
                                 committed=((line.committed - tracked) * share).quantize(CENT), source_line_id=line.id,
                                 plan_id=self.plan.id)
                self.db.add(new)
                self.db.flush()
                self.report.budget_transfers.append({"from_line": line.id, "to_line": new.id, "year": line.year,
                                                     "category": line.category, "from_unit": src.code,
                                                     "to_unit": dst.code, "amount": str(amount), "share": str(share)})
            line.transferred_out = (line.transferred_out + given).quantize(CENT)
            if not keep:
                line.status, line.closed_reason, line.closed_at, line.plan_id = "closed", reason, utcnow(), self.plan.id
        # people: explicit position lists per part; everything else stays (keep) or goes to the default part
        for dst, part in zip(created, parts, strict=True):
            ids = set(part.get("position_ids") or [])
            if ids:
                self.move_people(src, dst, position_ids=ids, reason=reason)
        if not keep:
            default_code = p.get("default_part") or parts[0]["code"]
            default = self.db.get(OrgUnit, self.new_ids.get(f"new:{default_code}", -1))
            if default is None:
                raise PlanError([f"split_unit: default_part {default_code!r} is not one of the new units"])
            self.reparent_children(src, default)
            self.move_people(src, default, reason=reason)
            self.repoint_records(src, default)
            self.rescope_assignments(src, default, reason=reason)
            self.archive(src, successor=default)
        return {"split": src.code, "into": [c.code for c in created], "original_kept": keep}

    def op_convert_to_authority(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        t = self.db.get(OrgUnitType, p.get("type_key", ""))
        if t is None or t.kind not in ("authority", "independent"):
            raise PlanError(["convert_to_authority: type_key must be an authority/independent unit type"])
        independence = p.get("independence", "none")
        if independence not in ("none", "oversight"):
            raise PlanError(["convert_to_authority: independence must be 'none' or 'oversight'"])
        before = unit_snapshot(u)
        u.type_key = t.key
        u.independence = independence
        if p.get("admin_parent_id", "head") == "head":
            u.admin_parent_id = self.head_unit().id
        elif p.get("admin_parent_id") is not None:
            u.admin_parent_id = self.unit(p["admin_parent_id"], "admin_parent_id").id
        else:
            u.admin_parent_id = None
        self.history(u, "convert_to_authority", before)
        return {"unit": u.code, "type": t.key, "independence": independence}

    def op_convert_to_company(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        c = p.get("company") or {}
        if not c.get("name_ar") or not c.get("name_en"):
            raise PlanError(["convert_to_company: company.name_ar and company.name_en are required"])
        supervisor = self.unit(p.get("supervising_unit_id") or u.financial_parent_id or self.head_unit().id,
                               "supervising_unit_id")
        ownership = Decimal(str(c.get("ownership_pct", 100)))
        company = Company(name_ar=c["name_ar"], name_en=c["name_en"],
                          relationship="wholly_owned" if ownership == 100 else "joint",
                          legal_form=c.get("legal_form", "LLC"), activity=c.get("activity") or u.mandate,
                          ownership_pct=ownership, capital=Decimal(str(c.get("capital", 0))),
                          origin_unit_id=u.id, supervising_unit_id=supervisor.id, status="in_formation",
                          founded_on=date.today())
        self.db.add(company)
        self.db.flush()
        reason = f"corporatised into {company.name_en} ({self.plan.ref})"
        # Remaining budget becomes a service/subsidy line under the supervising unit, tied to the company.
        self.transfer_budget(u, supervisor, company=company, category="company_subsidy", reason=reason)
        transfer_staff = bool(p.get("transfer_staff", True))
        if transfer_staff:
            for emp in self.db.scalars(select(Employee).where(Employee.unit_id == u.id, Employee.status == "active")):
                self.db.add(EmploymentHistory(employee_id=emp.id, from_unit_id=u.id, to_unit_id=None,
                                              from_position_id=emp.position_id, to_company_id=company.id,
                                              reason=reason, plan_id=self.plan.id))
                emp.status, emp.employer_company_id = "transferred_out", company.id
                self.report.employees_moved.append({"employee_id": emp.id, "from": u.code, "to": f"company:{company.id}"})
            n = self.db.execute(update(Position).where(Position.unit_id == u.id, Position.status != "abolished")
                                .values(status="abolished").execution_options(synchronize_session=False)).rowcount
            self.report.positions_moved += n
        else:
            dst = self.unit(p.get("reassign_staff_to"), "reassign_staff_to")
            self.move_people(u, dst, reason=reason)
        self.reparent_children(u, supervisor)
        self.repoint_records(u, supervisor)
        self.rescope_assignments(u, None, reason="converted to a company")
        self.archive(u, company=company)
        self.report.companies_created.append({"id": company.id, "name_en": company.name_en,
                                              "name_ar": company.name_ar, "ownership_pct": str(ownership),
                                              "supervising_unit": supervisor.code, "staff_transferred": transfer_staff})
        self.report.warnings.append(
            f"{company.name_en}: service delivery now depends on a contract/service agreement with the company. "
            f"Service types were moved to {supervisor.code} as the accountable unit.")
        return {"unit": u.code, "company_id": company.id}

    def op_archive_unit(self, p: dict) -> dict:
        u = self.unit(p["unit_id"])
        if p.get("successor_id") is not None:
            return self.op_merge_units({"source_ids": [u.id], "target_id": p["successor_id"]})
        blockers = []
        if self.db.scalar(select(func.count()).select_from(OrgUnit).where(OrgUnit.admin_parent_id == u.id,
                                                                          OrgUnit.status == "active")):
            blockers.append("has active child units")
        if self.db.scalar(select(func.count()).select_from(Employee).where(Employee.unit_id == u.id,
                                                                           Employee.status == "active")):
            blockers.append("has active employees")
        if self.db.scalar(select(func.count()).select_from(BudgetLine).where(
                BudgetLine.unit_id == u.id, BudgetLine.status == "active",
                BudgetLine.allocated - BudgetLine.transferred_out - BudgetLine.spent > 0)):
            blockers.append("has unspent active budget")
        if blockers:
            raise PlanError([f"archive_unit {u.code}: {', '.join(blockers)}. Give successor_id to transfer them."])
        for line in self.db.scalars(select(BudgetLine).where(BudgetLine.unit_id == u.id, BudgetLine.status == "active")):
            line.status, line.closed_reason, line.closed_at = "closed", "unit archived", utcnow()
        self.db.execute(update(Position).where(Position.unit_id == u.id, Position.status != "abolished")
                        .values(status="abolished").execution_options(synchronize_session=False))
        self.rescope_assignments(u, None, reason="archived")
        self.archive(u)
        return {"archived": u.code}

    # -- run
    def run(self) -> Report:
        budget_before, staff_before = budget_totals(self.db), headcount(self.db)
        for op in self.plan.operations:
            if op.op_type not in OP_TYPES:
                raise PlanError([f"operation {op.seq}: unknown type {op.op_type}"])
            try:
                result = getattr(self, f"op_{op.op_type}")(dict(op.params))
            except PlanError as e:
                raise PlanError([f"operation {op.seq} ({op.op_type}): {m}" for m in e.problems]) from None
            except (KeyError, TypeError, ValueError) as e:
                raise PlanError([f"operation {op.seq} ({op.op_type}): invalid parameters ({e})"]) from None
            self.db.flush()
            self.report.operations.append({"seq": op.seq, "type": op.op_type, "result": result})
        self.rehome_commitments()
        budget_after, staff_after = budget_totals(self.db), headcount(self.db)
        total_before = sum(staff_before.values())
        total_after = sum(staff_after.values())
        problems = structural_problems(self.db)
        budget_ok = all(budget_before.get(y, Decimal(0)) == budget_after.get(y, Decimal(0))
                        for y in set(budget_before) | set(budget_after))
        if not budget_ok:
            problems.append(f"budget totals changed: before {budget_before}, after {budget_after}")
        if total_before != total_after:
            problems.append(f"employee records changed: before {total_before}, after {total_after}")
        self.report.invariants = {
            "budget_totals_by_year": {str(y): str(v) for y, v in budget_after.items()},
            "budget_preserved": budget_ok, "employee_records_preserved": total_before == total_after,
            "headcount_by_status_before": staff_before, "headcount_by_status_after": staff_after,
            "structural_problems": problems,
        }
        if problems:
            raise PlanError(problems)
        return self.report


def preview(db: Session, plan: RestructuringPlan, actor_id: int) -> dict:
    """Apply the plan inside a savepoint, capture the report, roll everything back."""
    nested = db.begin_nested()
    try:
        report = Executor(db, plan, actor_id, approved_by=None).run().as_dict()
        report["ok"], report["problems"] = True, []
    except PlanError as e:
        report = {"ok": False, "problems": e.problems}
    finally:
        nested.rollback()
    db.expire_all()
    report["previewed_at"] = utcnow().isoformat()
    return report


def execute(db: Session, plan: RestructuringPlan, actor_id: int) -> dict:
    """Apply for real. Caller commits on success; any PlanError leaves the transaction to be rolled back."""
    return Executor(db, plan, actor_id, approved_by=plan.approved_by).run().as_dict()
