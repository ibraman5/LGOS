"""Module registry: what modules exist, what they depend on, what permissions they define, and whether they're on.

Adding a module later = add a ModuleSpec here (or register one from a plugin package) + its router.
The core never needs rebuilding.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class PermissionSpec:
    key: str
    ar: str
    en: str
    sensitive: bool = False


@dataclass
class ModuleSpec:
    key: str
    name_ar: str
    name_en: str
    depends_on: tuple[str, ...] = ()
    core: bool = False               # cannot be disabled
    default_enabled: bool = True
    optional_note: str = ""
    permissions: tuple[PermissionSpec, ...] = ()
    # returns human-readable blockers that must be resolved before disabling (e.g. active incidents)
    open_items: Callable[[Session], list[str]] | None = field(default=None, repr=False)


def _count(db: Session, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _ops_open(db: Session) -> list[str]:
    from app.ops.models import Incident
    n = _count(db, Incident, Incident.status != "resolved")
    return [f"{n} active incident(s) must be resolved or handed over"] if n else []


def _restructuring_open(db: Session) -> list[str]:
    from app.restructuring.models import RestructuringPlan
    n = _count(db, RestructuringPlan, RestructuringPlan.status.in_(("submitted", "approved")))
    return [f"{n} restructuring plan(s) awaiting approval/execution"] if n else []


def _memory_open(db: Session) -> list[str]:
    from app.memory.models import Directive
    n = _count(db, Directive, Directive.status.in_(("open", "in_progress")))
    return [f"{n} open directive(s) are still being tracked"] if n else []


def _workflow_open(db: Session) -> list[str]:
    from app.workflow.models import OPEN_CASE, Case
    n = _count(db, Case, Case.status.in_(OPEN_CASE))
    return [f"{n} open case(s) must be completed or cancelled"] if n else []


def _procurement_open(db: Session) -> list[str]:
    from app.procurement.models import Contract, Tender
    out = []
    n = _count(db, Tender, Tender.status.in_(("open", "evaluation")))
    if n:
        out.append(f"{n} tender(s) still open")
    n = _count(db, Contract, Contract.status == "active")
    if n:
        out.append(f"{n} active contract(s) are tracked here")
    return out


def _judiciary_open(db: Session) -> list[str]:
    from app.judiciary.models import CourtCase
    n = _count(db, CourtCase, CourtCase.status.in_(("filed", "scheduled", "in_session")))
    return [f"{n} pending court case(s)"] if n else []


def _oversight_open(db: Session) -> list[str]:
    from app.oversight.models import AuditFinding, IntegrityReport
    out = []
    n = _count(db, AuditFinding, AuditFinding.status != "closed")
    if n:
        out.append(f"{n} open audit finding(s)")
    n = _count(db, IntegrityReport, IntegrityReport.status.in_(("received", "assessing", "investigating")))
    if n:
        out.append(f"{n} integrity report(s) under handling")
    return out


P = PermissionSpec
MODULES: dict[str, ModuleSpec] = {m.key: m for m in [
    ModuleSpec("core", "النواة", "Core", core=True, permissions=(
        P("admin.users", "إدارة المستخدمين", "Manage users", True),
        P("admin.roles", "إدارة الأدوار والصلاحيات", "Manage roles and permissions", True),
        P("admin.delegate", "تفويض الصلاحيات", "Delegate own permissions"),
        P("admin.modules", "تفعيل وتعطيل الوحدات", "Enable/disable modules", True),
        P("admin.settings", "إعدادات الحكومة المحلية", "Government profile & settings", True),
        P("audit.read", "الاطلاع على سجل التدقيق", "Read audit log", True),
    )),
    ModuleSpec("org", "الهيكل المؤسسي", "Organisation", ("core",), core=True, permissions=(
        P("org.read", "عرض الهيكل", "View structure"),
        P("org.manage_types", "إدارة أنواع الوحدات", "Manage unit types"),
    )),
    ModuleSpec("hr", "الموارد البشرية", "Human resources", ("org",), permissions=(
        P("hr.read", "عرض المناصب والموظفين", "View positions and staff"),
        P("hr.sensitive.read", "عرض الرواتب والبيانات الحساسة", "View salaries and sensitive HR data", True),
        P("hr.manage", "إدارة الإجازات والحضور والتقييم", "Manage leave, attendance and evaluations"),
        P("hr.recruit", "إدارة التوظيف", "Manage recruitment"),
        P("hr.payroll.prepare", "إعداد مسيرات الرواتب", "Prepare payroll", True),
        P("hr.payroll.approve", "اعتماد مسيرات الرواتب", "Approve payroll", True),
    )),
    ModuleSpec("finance", "المالية والميزانية", "Finance & budget", ("org",), permissions=(
        P("finance.read", "عرض الميزانيات", "View budgets"),
        P("finance.manage", "تعديل الميزانيات", "Manage budgets", True),
    )),
    ModuleSpec("services", "الخدمات البلدية", "Municipal services", ("org",), permissions=(
        P("services.read", "عرض الطلبات والشكاوى", "View requests and complaints"),
        P("services.manage", "معالجة الطلبات", "Process requests"),
    )),
    ModuleSpec("projects", "المشاريع والبنية التحتية", "Projects & infrastructure", ("org", "finance"), permissions=(
        P("projects.read", "عرض المشاريع", "View projects"),
        P("projects.manage", "إدارة المشاريع", "Manage projects"),
    )),
    ModuleSpec("companies", "الشركات والاستثمار", "Companies & investment", ("org", "finance"), permissions=(
        P("companies.read", "عرض الشركات", "View companies"),
        P("companies.manage", "إدارة الشركات", "Manage companies", True),
        P("companies.ownership.propose", "اقتراح الخصخصة وتغيير الملكية", "Propose privatization / ownership changes", True),
        P("companies.ownership.approve", "اعتماد تغيير الملكية", "Approve ownership changes", True),
    )),
    ModuleSpec("ops", "مركز العمليات المحلي", "Local operations center", ("org", "services"), open_items=_ops_open,
               permissions=(
        P("ops.read", "عرض مركز العمليات", "View operations center"),
        P("ops.incident.manage", "إدارة الأزمات والحوادث", "Manage incidents and crises"),
        P("gis.manage", "إدارة الطبقات الجغرافية", "Manage GIS layers"),
    )),
    ModuleSpec("restructuring", "محرك إعادة الهيكلة", "Restructuring engine", ("org", "hr", "finance"),
               open_items=_restructuring_open, permissions=(
        P("org.restructure.draft", "إعداد خطط إعادة الهيكلة", "Draft restructuring plans"),
        P("org.restructure.approve", "اعتماد خطط إعادة الهيكلة", "Approve restructuring plans", True),
        P("org.restructure.execute", "تنفيذ خطط إعادة الهيكلة المعتمدة", "Execute approved plans", True),
    )),
    ModuleSpec("simulator", "محاكي القرارات", "Policy simulator", ("org", "hr", "finance", "services", "projects"),
               permissions=(P("simulator.run", "تشغيل المحاكي", "Run simulations"),)),
    ModuleSpec("memory", "الذاكرة المؤسسية", "Institutional memory", ("org",), open_items=_memory_open, permissions=(
        P("memory.read", "عرض الذاكرة المؤسسية", "Read institutional memory"),
        P("memory.write", "تسجيل القرارات والدروس", "Record decisions and lessons"),
        P("decision.approve", "اعتماد القرارات", "Approve decisions", True),
        P("directive.issue", "إصدار التوجيهات", "Issue directives"),
        P("directive.update", "تحديث تنفيذ التوجيهات", "Update directive progress"),
    )),
    ModuleSpec("dashboard", "مركز القيادة التنفيذي", "Executive command center", ("org",), permissions=(
        P("dashboard.executive", "لوحة القيادة الشاملة", "Full executive dashboard"),
    )),
    ModuleSpec("advisor", "المستشار الذكي", "AI advisor", ("org",), permissions=(
        P("advisor.use", "استخدام المستشار الذكي", "Use the AI advisor"),
        P("advisor.logs", "مراجعة سجلات المستشار", "Review advisor logs", True),
    )),
    ModuleSpec("workflow", "المعاملات وسير العمل", "Cases & workflow", ("org", "services"), open_items=_workflow_open,
               permissions=(
        P("workflow.read", "عرض المعاملات", "View cases"),
        P("workflow.process", "معالجة المعاملات", "Process cases"),
        P("workflow.design", "تصميم مسارات العمل", "Design workflows", True),
    )),
    ModuleSpec("portal", "بوابة المواطنين", "Citizen portal", ("workflow", "services"), permissions=(
        P("portal.manage", "إدارة البوابة والمواعيد والمدفوعات", "Manage portal, appointments and payments"),
    )),
    ModuleSpec("procurement", "المشتريات والعقود والأصول", "Procurement, contracts & assets", ("org", "finance"),
               open_items=_procurement_open, permissions=(
        P("procurement.read", "عرض المشتريات والعقود والأصول", "View procurement, contracts and assets"),
        P("procurement.request", "رفع طلبات الشراء", "Raise purchase requests"),
        P("procurement.approve", "اعتماد طلبات الشراء", "Approve purchase requests", True),
        P("procurement.award", "ترسية المنافسات", "Award tenders", True),
        P("contracts.manage", "إدارة العقود والمستخلصات", "Manage contracts and payments", True),
        P("assets.manage", "إدارة الأصول", "Manage assets"),
    )),
    ModuleSpec("oversight", "الرقابة والنزاهة", "Oversight & integrity", ("org",), open_items=_oversight_open, permissions=(
        P("oversight.read", "عرض الملاحظات الرقابية", "View audit findings"),
        P("oversight.manage", "إدارة الملاحظات وبلاغات النزاهة", "Manage findings and integrity reports", True),
        P("oversight.respond", "الرد على الملاحظات الرقابية", "Respond to audit findings"),
        P("integrity.declare", "الإفصاح عن تضارب المصالح", "Declare conflicts of interest"),
    )),
    ModuleSpec("police", "الشرطة والأمن المحلي", "Local police & public safety", ("org", "ops"), default_enabled=False,
               optional_note="aggregate, place-based data only", permissions=(
        P("police.read", "عرض مؤشرات السلامة العامة", "View public-safety indicators", True),
        P("police.manage", "تسجيل بلاغات السلامة والدوريات", "Record safety reports and patrols", True),
    )),
    ModuleSpec("judiciary", "القضاء والتشريعات المحلية", "Courts & local legislation", ("org",), default_enabled=False,
               open_items=_judiciary_open, optional_note="independent: executive sees statistics only", permissions=(
        P("judiciary.stats", "إحصاءات القضاء (مجمّعة)", "Court statistics (aggregate)"),
        P("judiciary.read", "عرض القضايا", "View court cases", True),
        P("judiciary.manage", "قيد القضايا وجدولة الجلسات", "File cases and schedule hearings", True),
        P("judiciary.judge", "إصدار الأحكام", "Issue judgments", True),
        P("legislation.draft", "صياغة اللوائح المحلية", "Draft local regulations"),
        P("legislation.enact", "إقرار اللوائح (المجلس)", "Enact regulations (council)", True),
    )),
    ModuleSpec("reports", "التقارير والتصدير", "Reports & exports", ("org",), permissions=(
        P("reports.use", "تصدير التقارير", "Export reports"),
        P("reports.schedule", "جدولة التقارير", "Schedule reports"),
    )),
    ModuleSpec("analytics", "التحليل الذكي المساعد", "AI-assisted analytics", ("services",), permissions=(
        P("analytics.use", "استخدام التصنيف وتحليل الصور", "Use classification and photo analysis"),
    )),
]}

IMPLEMENTED = set(MODULES)  # every listed module ships; optional ones are simply disabled by default


def all_permissions() -> list[tuple[str, PermissionSpec]]:
    return [(m.key, p) for m in MODULES.values() for p in m.permissions]


def dependents_of(key: str, enabled: set[str]) -> list[str]:
    return [m.key for m in MODULES.values() if key in m.depends_on and m.key in enabled]


def missing_dependencies(key: str, enabled: set[str]) -> list[str]:
    return [d for d in MODULES[key].depends_on if d not in enabled]
