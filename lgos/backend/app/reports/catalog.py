"""Report catalogue. Each report runs AS the requesting user: same permission and scope filters as the screens."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.authz import Principal
from app.db import utcnow


@dataclass
class Col:
    key: str
    ar: str
    en: str
    kind: str = "text"  # text | money | int | pct | date


@dataclass
class ReportDef:
    key: str
    title_ar: str
    title_en: str
    module: str
    permissions: tuple[str, ...]
    columns: list[Col]
    build: Callable[[Session, Principal, dict], tuple[list[dict], dict]]


def _units(db: Session) -> dict[int, tuple[str, str]]:
    from app.org.models import OrgUnit
    return {u.id: (u.name_ar, u.name_en) for u in db.scalars(select(OrgUnit))}


def _uname(units, uid, loc="ar"):
    n = units.get(uid)
    return (n[0] if loc == "ar" else n[1]) if n else "–"


def budget(db: Session, p: Principal, params: dict):
    from app.finance.models import BudgetLine
    year = int(params.get("year") or utcnow().year)
    units = _units(db)
    scope = p.unit_scope("finance.read")
    rows = []
    for x in db.scalars(select(BudgetLine).where(BudgetLine.year == year, BudgetLine.status == "active",
                                                 BudgetLine.unit_id.in_(scope)).order_by(BudgetLine.unit_id, BudgetLine.category)):
        alloc = x.allocated - x.transferred_out
        rows.append({"unit_ar": _uname(units, x.unit_id), "unit_en": _uname(units, x.unit_id, "en"), "category": x.category,
                     "allocated": alloc, "spent": x.spent, "committed": x.committed, "available": alloc - x.spent - x.committed,
                     "execution": float(x.spent / alloc) if alloc else None})
    tot = sum((r["allocated"] for r in rows), Decimal(0))
    spent = sum((r["spent"] for r in rows), Decimal(0))
    return rows, {"year": year, "allocated": tot, "spent": spent, "execution": float(spent / tot) if tot else None}


def services(db: Session, p: Principal, params: dict):
    from app.ops.models import ServiceRequest, ServiceType
    scope = p.unit_scope("services.read")
    now = utcnow()
    rows = []
    for t in db.scalars(select(ServiceType).order_by(ServiceType.name_en)):
        q = select(ServiceRequest).where(ServiceRequest.type_id == t.id, ServiceRequest.unit_id.in_(scope))
        reqs = db.scalars(q).all()
        if not reqs:
            continue
        closed = [r for r in reqs if r.closed_at]
        on_time = [r for r in closed if r.closed_at <= r.due_at]
        open_ = [r for r in reqs if r.status in ("open", "in_progress")]
        sat = [r.satisfaction for r in reqs if r.satisfaction]
        rows.append({"service_ar": t.name_ar, "service_en": t.name_en, "total": len(reqs), "open": len(open_),
                     "overdue": sum(1 for r in open_ if r.due_at < now),
                     "on_time": len(on_time) / len(closed) if closed else None,
                     "avg_days": round(sum((r.closed_at - r.created_at).total_seconds() for r in closed) / 86400 / len(closed), 1) if closed else None,
                     "satisfaction": round(sum(sat) / len(sat), 2) if sat else None})
    return rows, {"services": len(rows), "requests": sum(r["total"] for r in rows)}


def projects(db: Session, p: Principal, params: dict):
    from app.projects.models import Project
    units = _units(db)
    scope = p.unit_scope("projects.read")
    rows = []
    for x in db.scalars(select(Project).where(Project.unit_id.in_(scope)).order_by(Project.code)):
        rows.append({"code": x.code, "name_ar": x.name_ar, "name_en": x.name_en, "unit_ar": _uname(units, x.unit_id),
                     "unit_en": _uname(units, x.unit_id, "en"), "status": x.status, "progress": float(x.progress) / 100,
                     "planned_progress": float(x.planned_progress) / 100, "planned_cost": x.planned_cost, "actual_cost": x.actual_cost,
                     "delay_days": max(0, (x.forecast_end - x.planned_end).days) if x.forecast_end else 0})
    return rows, {"projects": len(rows), "delayed": sum(1 for r in rows if (r["delay_days"] or 0) > 0)}


def cases(db: Session, p: Principal, params: dict):
    from app.workflow.api import stats
    s = stats(db, p)
    rows = [{"service_ar": x["name_ar"], "service_en": x["name_en"], "open": x["open"], "overdue": x["overdue"],
             "approved": x["approved"], "rejected": x["rejected"], "avg_cycle_days": x["avg_cycle_days"]} for x in s["services"]]
    return rows, {"open": s["open"], "overdue": s["overdue"], "escalated": s["escalated"]}


def contracts(db: Session, p: Principal, params: dict):
    from app.procurement.models import Contract, Vendor
    units = _units(db)
    scope = p.unit_scope("procurement.read")
    rows = []
    for c, v in db.execute(select(Contract, Vendor).join(Vendor, Vendor.id == Contract.vendor_id)
                           .where(Contract.unit_id.in_(scope)).order_by(Contract.end_date)).all():
        rows.append({"ref": c.ref, "title": c.title, "vendor_ar": v.name_ar, "vendor_en": v.name_en,
                     "unit_ar": _uname(units, c.unit_id), "unit_en": _uname(units, c.unit_id, "en"), "value": c.value,
                     "paid": c.paid, "end_date": c.end_date, "status": c.status})
    return rows, {"contracts": len(rows), "value": sum((r["value"] for r in rows), Decimal(0))}


def headcount(db: Session, p: Principal, params: dict):
    from app.hr.models import Employee, Position
    units = _units(db)
    scope = p.unit_scope("hr.read")
    rows = []
    for uid in sorted(scope):
        filled = db.scalar(select(func.count()).select_from(Position).where(Position.unit_id == uid, Position.status == "filled")) or 0
        vacant = db.scalar(select(func.count()).select_from(Position).where(Position.unit_id == uid, Position.status == "vacant")) or 0
        emps = db.scalar(select(func.count()).select_from(Employee).where(Employee.unit_id == uid, Employee.status == "active")) or 0
        if filled or vacant or emps:
            rows.append({"unit_ar": _uname(units, uid), "unit_en": _uname(units, uid, "en"), "employees": emps,
                         "filled": filled, "vacant": vacant})
    return rows, {"employees": sum(r["employees"] for r in rows), "vacant": sum(r["vacant"] for r in rows)}


def directives(db: Session, p: Principal, params: dict):
    from app.memory.models import Directive
    units = _units(db)
    rows = []
    for x in db.scalars(select(Directive).order_by(Directive.due_date)):
        if not p.can("memory.read", unit_id=x.unit_id) and not p.has_global("memory.read"):
            continue
        rows.append({"ref": x.ref, "text": x.text[:200], "unit_ar": _uname(units, x.unit_id), "unit_en": _uname(units, x.unit_id, "en"),
                     "due_date": x.due_date, "progress": (x.progress or 0) / 100, "status": x.status})
    return rows, {"directives": len(rows), "overdue": sum(1 for r in rows if r["status"] not in ("done", "cancelled") and r["due_date"] < date.today())}


def findings(db: Session, p: Principal, params: dict):
    from app.oversight.api import _visible
    from app.oversight.models import AuditFinding
    units = _units(db)
    rows = [{"ref": f.ref, "title": f.title, "unit_ar": _uname(units, f.subject_unit_id), "unit_en": _uname(units, f.subject_unit_id, "en"),
             "severity": f.severity, "status": f.status, "due_date": f.due_date}
            for f in db.scalars(select(AuditFinding).order_by(AuditFinding.severity.desc())) if _visible(p, f)]
    return rows, {"findings": len(rows), "open": sum(1 for r in rows if r["status"] != "closed")}


def court_stats(db: Session, p: Principal, params: dict):
    from app.judiciary.api import stats
    s = stats(db, p)
    rows = [{"kind": k["kind"], "total": k["total"], "pending": k["pending"], "decided": k["decided"]} for k in s["by_kind"]]
    return rows, {"pending": s["pending"], "median_days_to_judgment": s["median_days_to_judgment"]}


C = Col
REPORTS: dict[str, ReportDef] = {r.key: r for r in [
    ReportDef("budget_execution", "تنفيذ الميزانية حسب الجهة والبند", "Budget execution by body and line", "finance", ("finance.read",),
              [C("unit_ar", "الجهة", "Body"), C("category", "البند", "Line"), C("allocated", "المعتمد", "Allocated", "money"),
               C("spent", "المصروف", "Spent", "money"), C("committed", "الملتزم به", "Committed", "money"),
               C("available", "المتاح", "Available", "money"), C("execution", "نسبة التنفيذ", "Execution", "pct")], budget),
    ReportDef("service_performance", "أداء الخدمات البلدية", "Municipal service performance", "services", ("services.read",),
              [C("service_ar", "الخدمة", "Service"), C("total", "الإجمالي", "Total", "int"), C("open", "مفتوحة", "Open", "int"),
               C("overdue", "متأخرة", "Overdue", "int"), C("on_time", "الالتزام بالمدة", "On time", "pct"),
               C("avg_days", "متوسط الإغلاق (يوم)", "Avg days to close"), C("satisfaction", "الرضا", "Satisfaction")], services),
    ReportDef("projects_status", "حالة المشاريع", "Projects status", "projects", ("projects.read",),
              [C("code", "الرمز", "Code"), C("name_ar", "المشروع", "Project"), C("unit_ar", "الجهة", "Body"),
               C("progress", "الإنجاز", "Progress", "pct"), C("planned_progress", "المخطط", "Planned", "pct"),
               C("planned_cost", "التكلفة المخططة", "Planned cost", "money"), C("actual_cost", "التكلفة الفعلية", "Actual cost", "money"),
               C("delay_days", "التأخير (يوم)", "Delay (days)", "int")], projects),
    ReportDef("cases_sla", "المعاملات والالتزام بالمدد", "Cases and SLA", "workflow", ("workflow.read",),
              [C("service_ar", "الخدمة", "Service"), C("open", "مفتوحة", "Open", "int"), C("overdue", "متأخرة", "Overdue", "int"),
               C("approved", "معتمدة", "Approved", "int"), C("rejected", "مرفوضة", "Rejected", "int"),
               C("avg_cycle_days", "متوسط الدورة (يوم)", "Avg cycle (days)")], cases),
    ReportDef("contracts_register", "سجل العقود", "Contracts register", "procurement", ("procurement.read",),
              [C("ref", "الرقم", "Ref"), C("title", "العقد", "Contract"), C("vendor_ar", "المورد", "Vendor"), C("unit_ar", "الجهة", "Body"),
               C("value", "القيمة", "Value", "money"), C("paid", "المصروف", "Paid", "money"), C("end_date", "الانتهاء", "Ends", "date"),
               C("status", "الحالة", "Status")], contracts),
    ReportDef("headcount", "القوى العاملة والشواغر", "Headcount and vacancies", "hr", ("hr.read",),
              [C("unit_ar", "الجهة", "Body"), C("employees", "الموظفون", "Employees", "int"), C("filled", "مناصب مشغولة", "Filled", "int"),
               C("vacant", "شواغر", "Vacant", "int")], headcount),
    ReportDef("directives_followup", "متابعة التوجيهات", "Directives follow-up", "memory", ("memory.read",),
              [C("ref", "الرقم", "Ref"), C("text", "التوجيه", "Directive"), C("unit_ar", "الجهة", "Body"), C("due_date", "الموعد", "Due", "date"),
               C("progress", "الإنجاز", "Progress", "pct"), C("status", "الحالة", "Status")], directives),
    ReportDef("audit_findings", "الملاحظات الرقابية", "Audit findings", "oversight", ("oversight.read", "oversight.manage", "oversight.respond"),
              [C("ref", "الرقم", "Ref"), C("title", "الملاحظة", "Finding"), C("unit_ar", "الجهة", "Body"), C("severity", "الخطورة", "Severity", "int"),
               C("status", "الحالة", "Status"), C("due_date", "الموعد", "Due", "date")], findings),
    ReportDef("court_statistics", "إحصاءات القضاء (مجمعة)", "Court statistics (aggregate)", "judiciary", ("judiciary.stats", "judiciary.read"),
              [C("kind", "النوع", "Kind"), C("total", "الإجمالي", "Total", "int"), C("pending", "منظورة", "Pending", "int"),
               C("decided", "مفصول فيها", "Decided", "int")], court_stats),
]}


def visible_reports(p: Principal, modules: set[str]) -> list[ReportDef]:
    return [r for r in REPORTS.values() if r.module in modules and any(p.has_any(x) for x in r.permissions)]
