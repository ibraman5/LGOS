"""Policy simulator – deterministic, data-driven estimates of a decision's effects before it is taken.

Not a forecast. Every scenario:
  * reads current data (payroll, budgets, positions, service performance, projects) – nothing is guessed,
  * exposes every assumption with a conservative / base / optimistic value the user can change,
  * returns results at all three levels, plus the source records behind each figure,
  * lists risks derived from the data (e.g. very different SLA levels between units being merged).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.authz import OrgIndex
from app.finance.models import BudgetLine
from app.hr.models import Employee, Position
from app.ops.models import ServiceRequest, ServiceType
from app.org.models import OrgUnit
from app.projects.models import Project

LEVELS = ("conservative", "base", "optimistic")


class SimulationError(ValueError):
    pass


@dataclass(frozen=True)
class Assumption:
    key: str
    ar: str
    en: str
    conservative: float
    base: float
    optimistic: float
    unit: str  # ratio | months | currency | points | count

    def as_dict(self, override: dict | None = None) -> dict:
        d = {"key": self.key, "ar": self.ar, "en": self.en, "unit": self.unit,
             "conservative": self.conservative, "base": self.base, "optimistic": self.optimistic}
        if override and self.key in override:
            d.update({lvl: float(override[self.key].get(lvl, d[lvl])) for lvl in LEVELS}
                     if isinstance(override[self.key], dict) else {"base": float(override[self.key])})
            d["overridden"] = True
        return d


A = Assumption
ASSUMPTIONS: dict[str, list[Assumption]] = {
    "merge": [
        A("duplicate_mgmt_share", "نسبة المناصب الإدارية المتكررة غير القيادية", "Share of non-head management roles that duplicate", 0.15, 0.30, 0.45, "ratio"),
        A("mgmt_savings_realisation", "نسبة تحقق وفر المناصب المتكررة", "Realisation of savings on duplicate roles", 0.40, 0.65, 0.90, "ratio"),
        A("support_synergy_rate", "وفر الخدمات المساندة من ميزانية التشغيل والصيانة", "Support-function synergy on operations & maintenance budget", 0.02, 0.05, 0.08, "ratio"),
        A("transition_payroll_months", "تكلفة الانتقال بأشهر من الرواتب المجمعة", "One-off transition cost, months of combined payroll", 0.40, 0.25, 0.15, "months"),
        A("integration_fixed_cost", "تكلفة دمج الأنظمة والمقرات (مرة واحدة)", "Systems & premises integration (one-off)", 900000, 500000, 250000, "currency"),
        A("sla_dip_points", "تراجع مؤقت في الالتزام بالمدة (نقاط مئوية)", "Temporary SLA dip during transition (pp)", 10, 5, 2, "points"),
        A("transition_months", "مدة الانتقال بالأشهر", "Transition period (months)", 12, 6, 4, "months"),
    ],
    "corporatize": [
        A("efficiency_gain", "مكاسب الكفاءة التشغيلية", "Operating efficiency gain", 0.03, 0.08, 0.15, "ratio"),
        A("company_overhead", "أعباء الشركة (مجلس، تدقيق، إدارة)", "Company overhead (board, audit, admin)", 0.06, 0.04, 0.03, "ratio"),
        A("contractor_margin", "هامش ربح المتعهد (في الإسناد الخارجي)", "Contractor margin (outsourcing only)", 0.15, 0.12, 0.08, "ratio"),
        A("oversight_fte", "موظفو إدارة العقد والرقابة", "Contract-management / oversight staff (FTE)", 5, 3, 2, "count"),
        A("transition_cost_rate", "تكلفة الانتقال من التكلفة السنوية (مرة واحدة)", "One-off transition cost, share of annual cost", 0.15, 0.10, 0.05, "ratio"),
        A("staff_acceptance", "نسبة قبول الموظفين للانتقال", "Staff accepting transfer", 0.70, 0.85, 0.95, "ratio"),
        A("fee_revenue_retained", "نسبة الرسوم التي تبقى للحكومة", "Share of service fees retained by government", 0.0, 0.5, 1.0, "ratio"),
    ],
    "budget_cut": [
        A("sla_elasticity", "تراجع الالتزام بالمدة لكل 10% تخفيض تشغيلي (نقاط)", "SLA drop per 10% operations cut (pp)", 5.0, 3.0, 1.5, "points"),
        A("maintenance_backlog_factor", "تكلفة الصيانة المؤجلة لاحقاً لكل ريال موفر", "Deferred maintenance cost later per unit saved", 1.6, 1.3, 1.1, "ratio"),
    ],
    "new_unit": [
        A("operations_ratio", "تكاليف التشغيل كنسبة من الرواتب", "Operations cost as share of payroll", 0.50, 0.35, 0.25, "ratio"),
        A("setup_cost_per_head", "تكلفة التأسيس لكل موظف (مرة واحدة)", "Setup cost per head (one-off)", 40000, 25000, 15000, "currency"),
        A("ramp_up_months", "مدة الوصول للتشغيل الكامل (أشهر)", "Months to full operation", 18, 12, 6, "months"),
    ],
}

KIND_META = {
    "merge": {"ar": "دمج وحدتين أو أكثر", "en": "Merge two or more units",
              "inputs": {"unit_ids": "list[int] (≥2)", "target_id": "int, one of unit_ids"}},
    "corporatize": {"ar": "تحويل خدمة إلى شركة أو إسنادها", "en": "Corporatise or outsource a service",
                    "inputs": {"unit_id": "int", "mode": "corporatize | outsource"}},
    "budget_cut": {"ar": "تخفيض ميزانية", "en": "Budget cut",
                   "inputs": {"pct": "0-0.5", "unit_id": "int (optional)", "category": "str (optional)",
                              "protect_payroll": "bool (default true)"}},
    "new_unit": {"ar": "إنشاء جهة جديدة", "en": "Create a new unit / body",
                 "inputs": {"name_en": "str", "name_ar": "str", "staffing": "[{title, count, monthly_salary?, management?}]",
                            "transfer_from": "[{unit_id, share}] (optional)"}},
}


def _f(x) -> float:
    return float(x or 0)


def r0(x: float) -> float:
    return float(round(x))


class Data:
    """Read-only access to the figures a scenario needs, recording which records were used."""

    def __init__(self, db: Session, year: int | None = None):
        self.db = db
        self.year = year or db.scalar(select(func.max(BudgetLine.year)).where(BudgetLine.status == "active"))
        self.org = OrgIndex.load(db)
        self.sources: list[dict] = []

    def family(self, unit_id: int) -> set[int]:
        if unit_id not in self.org.all_ids():
            raise SimulationError(f"unit {unit_id} does not exist")
        return {unit_id} | {u for u in self.org.descendants(unit_id) if self.org.status.get(u) == "active"}

    def unit(self, uid: int) -> OrgUnit:
        u = self.db.get(OrgUnit, uid)
        if u is None or u.status != "active":
            raise SimulationError(f"unit {uid} is not an active unit")
        return u

    def payroll(self, units: set[int]) -> dict:
        rows = self.db.execute(select(Employee.id, Employee.monthly_salary, Position.is_management, Position.is_head)
                               .outerjoin(Position, Employee.position_id == Position.id)
                               .where(Employee.unit_id.in_(units), Employee.status == "active")).all()
        mgmt = [r for r in rows if r.is_management and not r.is_head]
        heads = [r for r in rows if r.is_head]
        out = {
            "headcount": len(rows), "monthly": sum(_f(r.monthly_salary) for r in rows),
            "management_count": len(mgmt) + len(heads), "heads": len(heads),
            "mgmt_avg_monthly": (sum(_f(r.monthly_salary) for r in mgmt) / len(mgmt)) if mgmt else 0.0,
            "head_avg_monthly": (sum(_f(r.monthly_salary) for r in heads) / len(heads)) if heads else 0.0,
            "avg_monthly": (sum(_f(r.monthly_salary) for r in rows) / len(rows)) if rows else 0.0,
        }
        self.sources.append({"table": "employees", "filter": f"active, unit in {sorted(units)}",
                             "records": len(rows), "used_for": "payroll, headcount, management roles"})
        return out

    def budget(self, units: set[int]) -> dict:
        rows = self.db.execute(select(BudgetLine.id, BudgetLine.category, BudgetLine.allocated - BudgetLine.transferred_out,
                                      BudgetLine.spent, BudgetLine.committed)
                               .where(BudgetLine.unit_id.in_(units), BudgetLine.year == self.year,
                                      BudgetLine.status == "active")).all()
        by: dict[str, dict] = {}
        for _id, cat, alloc, spent, committed in rows:
            b = by.setdefault(cat, {"allocated": 0.0, "spent": 0.0, "committed": 0.0})
            b["allocated"] += _f(alloc)
            b["spent"] += _f(spent)
            b["committed"] += _f(committed)
        self.sources.append({"table": "budget_lines", "filter": f"year {self.year}, active, unit in {sorted(units)}",
                             "records": [r[0] for r in rows], "used_for": "budget by category"})
        return by

    def services(self, units: set[int], days: int = 365) -> dict:
        since = datetime.now(UTC) - timedelta(days=days)
        rows = self.db.execute(select(ServiceRequest.status, ServiceRequest.due_at, ServiceRequest.closed_at,
                                      ServiceRequest.satisfaction, ServiceRequest.type_id)
                               .where(ServiceRequest.unit_id.in_(units), ServiceRequest.created_at >= since)).all()
        closed = [r for r in rows if r.status in ("closed", "rejected")]
        on_time = sum(1 for r in closed if r.closed_at and r.closed_at <= r.due_at)
        sats = [r.satisfaction for r in rows if r.satisfaction]
        now = datetime.now(UTC)
        fees = 0.0
        types = {t.id: t for t in self.db.scalars(select(ServiceType).where(ServiceType.owning_unit_id.in_(units)))}
        for r in rows:
            if r.type_id in types:
                fees += _f(types[r.type_id].fee)
        self.sources.append({"table": "service_requests", "filter": f"last {days} days, unit in {sorted(units)}",
                             "records": len(rows), "used_for": "volumes, SLA compliance, satisfaction, fee revenue"})
        return {"requests": len(rows), "closed": len(closed),
                "sla": (on_time / len(closed)) if closed else None,
                "satisfaction": (sum(sats) / len(sats)) if sats else None,
                "open": sum(1 for r in rows if r.status in ("open", "in_progress")),
                "overdue": sum(1 for r in rows if r.status in ("open", "in_progress") and r.due_at < now),
                "fee_revenue": fees}

    def projects(self, units: set[int]) -> list[Project]:
        rows = self.db.scalars(select(Project).where(Project.unit_id.in_(units),
                                                     Project.status.in_(("planned", "in_progress", "on_hold")))).all()
        self.sources.append({"table": "projects", "filter": f"open, unit in {sorted(units)}",
                             "records": [p.id for p in rows], "used_for": "projects affected"})
        return list(rows)

    def total_budget(self) -> float:
        return _f(self.db.scalar(select(func.sum(BudgetLine.allocated - BudgetLine.transferred_out))
                                 .where(BudgetLine.year == self.year)))


def _assumptions(kind: str, override: dict | None) -> tuple[list[dict], dict[str, dict[str, float]]]:
    listed = [a.as_dict(override) for a in ASSUMPTIONS[kind]]
    values = {a["key"]: {lvl: a[lvl] for lvl in LEVELS} for a in listed}
    return listed, values


# ---------------------------------------------------------------- scenarios
def simulate_merge(d: Data, inputs: dict, av: dict) -> dict:
    ids = [int(x) for x in inputs.get("unit_ids", [])]
    if len(set(ids)) < 2:
        raise SimulationError("merge needs at least two different unit_ids")
    target = int(inputs.get("target_id") or ids[0])
    if target not in ids:
        raise SimulationError("target_id must be one of unit_ids")
    units = [d.unit(i) for i in ids]
    fams = {u.id: d.family(u.id) for u in units}
    pay = {u.id: d.payroll(fams[u.id]) for u in units}
    bud = {u.id: d.budget(fams[u.id]) for u in units}
    svc = {u.id: d.services(fams[u.id]) for u in units}
    all_units = set().union(*fams.values())
    projects = d.projects(all_units)
    sources = [u for u in units if u.id != target]

    combined_monthly = sum(p["monthly"] for p in pay.values())
    opsmaint = sum(b.get(c, {}).get("allocated", 0) for b in bud.values() for c in ("operations", "maintenance"))
    head_dup = sum(pay[s.id]["heads"] for s in sources)
    head_cost = sum(pay[s.id]["heads"] * pay[s.id]["head_avg_monthly"] * 12 for s in sources)
    other_mgmt = sum(pay[s.id]["management_count"] - pay[s.id]["heads"] for s in sources)

    levels = {}
    for lvl in LEVELS:
        a = {k: v[lvl] for k, v in av.items()}
        dup_other = other_mgmt * a["duplicate_mgmt_share"]
        dup_other_cost = dup_other * (sum(pay[s.id]["mgmt_avg_monthly"] for s in sources) / max(len(sources), 1)) * 12
        mgmt_savings = (head_cost + dup_other_cost) * a["mgmt_savings_realisation"]
        synergy = opsmaint * a["support_synergy_rate"]
        annual = mgmt_savings + synergy
        one_off = combined_monthly * a["transition_payroll_months"] + a["integration_fixed_cost"]
        phase = (0.5, 0.9, 1.0)
        yearly = [annual * f for f in phase]
        levels[lvl] = {
            "annual_savings_steady_state": r0(annual), "management_savings": r0(mgmt_savings),
            "support_synergies": r0(synergy), "one_off_transition_cost": r0(one_off),
            "net_by_year": [r0(yearly[0] - one_off), r0(yearly[1]), r0(yearly[2])],
            "net_3_years": r0(sum(yearly) - one_off),
            "payback_months": r0(one_off / (annual / 12)) if annual > 0 else None,
            "duplicate_management_roles": round(head_dup + dup_other, 1),
            "sla_during_transition": _sla_weighted(svc, a["sla_dip_points"]),
            "transition_months": a["transition_months"],
        }

    sla_vals = {u.code: svc[u.id]["sla"] for u in units if svc[u.id]["sla"] is not None}
    risks = []
    if len(sla_vals) >= 2 and max(sla_vals.values()) - min(sla_vals.values()) >= 0.15:
        risks.append({"level": "high", "en": f"Service levels differ widely ({_pcts(sla_vals)}); processes must be harmonised before merging.",
                      "ar": f"تفاوت كبير في مستوى الالتزام بالمدة ({_pcts(sla_vals)})؛ يلزم توحيد الإجراءات قبل الدمج."})
    if head_dup:
        risks.append({"level": "medium", "en": f"{head_dup} unit head role(s) become duplicate; an HR decision is required (no automatic termination).",
                      "ar": f"{head_dup} منصب قيادي يصبح مكرراً؛ يلزم قرار من الموارد البشرية (لا إنهاء تلقائي للخدمة)."})
    if projects:
        risks.append({"level": "medium", "en": f"{len(projects)} active project(s) change owner; contracts and reporting lines must be updated.",
                      "ar": f"{len(projects)} مشروع قائم تتغير جهته المسؤولة؛ يلزم تحديث العقود وخطوط المتابعة."})
    total_open = sum(s["open"] for s in svc.values())
    if total_open > 100:
        risks.append({"level": "medium", "en": f"{total_open} open requests transfer during the change; plan a backlog clearance.",
                      "ar": f"{total_open} طلباً مفتوحاً ستنتقل أثناء التغيير؛ يلزم خطة لإنجاز المتأخرات."})
    headcount = sum(p["headcount"] for p in pay.values())
    mgmt_before = sum(p["management_count"] for p in pay.values())
    base = levels["base"]
    mgmt_after = mgmt_before - base["duplicate_management_roles"]
    return {
        "headline": {"en": f"Merging into {d.unit(target).name_en}: about {_m(base['annual_savings_steady_state'])} a year once complete, "
                           f"after a one-off {_m(base['one_off_transition_cost'])}.",
                     "ar": f"الدمج في {d.unit(target).name_ar}: وفر سنوي يقارب {_m(base['annual_savings_steady_state'])} بعد اكتمال الانتقال، "
                           f"مقابل تكلفة لمرة واحدة قدرها {_m(base['one_off_transition_cost'])}."},
        "financial": levels,
        "administrative": {
            "units_before": len(all_units), "units_after": len(all_units) - len(sources),
            "headcount": headcount, "management_roles_before": mgmt_before,
            "management_roles_after_base": round(mgmt_after, 1),
            "span_of_control_before": round(headcount / mgmt_before, 1) if mgmt_before else None,
            "span_of_control_after_base": round(headcount / mgmt_after, 1) if mgmt_after else None,
            "per_unit": [{"unit_id": u.id, "code": u.code, "name_ar": u.name_ar, "name_en": u.name_en,
                          "headcount": pay[u.id]["headcount"], "annual_payroll": r0(pay[u.id]["monthly"] * 12),
                          "management_roles": pay[u.id]["management_count"],
                          "budget": {k: r0(v["allocated"]) for k, v in bud[u.id].items()}} for u in units],
        },
        "operational": {
            "requests_last_12m": sum(s["requests"] for s in svc.values()),
            "open_requests": total_open, "overdue_requests": sum(s["overdue"] for s in svc.values()),
            "sla_by_unit": {u.code: svc[u.id]["sla"] for u in units},
            "satisfaction_by_unit": {u.code: svc[u.id]["satisfaction"] for u in units},
            "sla_combined_now": _sla_weighted(svc, 0),
            "projects_affected": [_proj(p) for p in projects],
        },
        "risks": risks,
        "plan_template": {"op_type": "merge_units", "params": {"source_ids": [s.id for s in sources], "target_id": target}},
    }


def simulate_corporatize(d: Data, inputs: dict, av: dict) -> dict:
    u = d.unit(int(inputs["unit_id"]))
    mode = inputs.get("mode", "corporatize")
    if mode not in ("corporatize", "outsource"):
        raise SimulationError("mode must be corporatize or outsource")
    fam = d.family(u.id)
    pay, bud, svc = d.payroll(fam), d.budget(fam), d.services(fam)
    projects = d.projects(fam)
    payroll_annual = pay["monthly"] * 12
    direct = payroll_annual + sum(bud.get(c, {}).get("allocated", 0) for c in ("operations", "maintenance"))
    if direct <= 0:
        raise SimulationError(f"{u.code} has no payroll or operating budget to transfer")
    avg_salary_annual = pay["avg_monthly"] * 12 or 120000
    levels = {}
    for lvl in LEVELS:
        a = {k: v[lvl] for k, v in av.items()}
        markup = a["company_overhead"] if mode == "corporatize" else a["contractor_margin"]
        contract = direct * (1 - a["efficiency_gain"]) * (1 + markup)
        oversight = a["oversight_fte"] * avg_salary_annual
        fee_loss = svc["fee_revenue"] * (1 - a["fee_revenue_retained"])
        new_cost = contract + oversight + fee_loss
        annual = direct - new_cost
        one_off = direct * a["transition_cost_rate"]
        yearly = [annual * 0.6, annual, annual]
        levels[lvl] = {
            "current_direct_cost": r0(direct), "contract_or_company_cost": r0(contract),
            "oversight_cost": r0(oversight), "fee_revenue_lost": r0(fee_loss),
            "annual_net_change": r0(annual), "one_off_transition_cost": r0(one_off),
            "net_by_year": [r0(yearly[0] - one_off), r0(yearly[1]), r0(yearly[2])],
            "net_3_years": r0(sum(yearly) - one_off),
            "staff_transferring": r0(pay["headcount"] * a["staff_acceptance"]),
            "staff_needing_redeployment": r0(pay["headcount"] * (1 - a["staff_acceptance"])),
        }
    base = levels["base"]
    risks = [
        {"level": "high", "en": "Service quality becomes a contract matter: define SLAs, penalties and step-in rights before transfer.",
         "ar": "تصبح جودة الخدمة مسألة تعاقدية: يجب تحديد مستويات الخدمة والغرامات وحق التدخل قبل النقل."},
        {"level": "medium", "en": "Dependence on one provider; plan exit and re-tender terms to avoid lock-in.",
         "ar": "الاعتماد على مزود واحد؛ يجب التخطيط لشروط الخروج وإعادة الطرح لتجنب الاحتكار."},
    ]
    if base["annual_net_change"] < 0:
        risks.insert(0, {"level": "high", "en": "At base assumptions this costs more than in-house delivery.",
                         "ar": "وفق الافتراضات الأساسية تكون التكلفة أعلى من التشغيل الذاتي."})
    if svc["fee_revenue"] > 0:
        risks.append({"level": "medium", "en": f"The unit's services generated about {_m(svc['fee_revenue'])} in fees last year; agree who keeps them.",
                      "ar": f"حققت خدمات الوحدة رسوماً تقارب {_m(svc['fee_revenue'])} في العام الماضي؛ يجب الاتفاق على الجهة التي تحصّلها."})
    if pay["headcount"]:
        risks.append({"level": "medium", "en": f"{pay['headcount']} employees affected; transfer terms must protect accrued rights.",
                      "ar": f"{pay['headcount']} موظفاً متأثرون؛ يجب أن تحفظ شروط النقل حقوقهم المكتسبة."})
    label_en = "a local government company" if mode == "corporatize" else "a private contractor"
    label_ar = "شركة مملوكة للحكومة المحلية" if mode == "corporatize" else "متعهد من القطاع الخاص"
    sign_en = "saves" if base["annual_net_change"] >= 0 else "costs an extra"
    sign_ar = "يوفر" if base["annual_net_change"] >= 0 else "يكلف إضافياً"
    return {
        "headline": {"en": f"Moving {u.name_en} to {label_en} {sign_en} about {_m(abs(base['annual_net_change']))} a year (base case).",
                     "ar": f"نقل {u.name_ar} إلى {label_ar} {sign_ar} نحو {_m(abs(base['annual_net_change']))} سنوياً (الحالة الأساسية)."},
        "financial": levels,
        "administrative": {"units_archived": len(fam), "headcount": pay["headcount"],
                           "annual_payroll": r0(payroll_annual), "positions_affected": pay["headcount"],
                           "mode": mode},
        "operational": {"requests_last_12m": svc["requests"], "sla_now": svc["sla"], "satisfaction_now": svc["satisfaction"],
                        "recommended_contract_sla": max(svc["sla"] or 0, 0.9),
                        "projects_to_reassign": [_proj(p) for p in projects]},
        "risks": risks,
        "plan_template": {"op_type": "convert_to_company", "params": {
            "unit_id": u.id, "transfer_staff": True,
            "company": {"name_en": f"{u.name_en} Company", "name_ar": f"شركة {u.name_ar}",
                        "ownership_pct": 100 if mode == "corporatize" else 0}}} if mode == "corporatize" else None,
    }


def simulate_budget_cut(d: Data, inputs: dict, av: dict) -> dict:
    pct = float(inputs.get("pct", 0))
    if not 0 < pct <= 0.5:
        raise SimulationError("pct must be between 0 and 0.5")
    protect_payroll = bool(inputs.get("protect_payroll", True))
    if inputs.get("unit_id"):
        scope_units = d.family(int(inputs["unit_id"]))
        scope_label = d.unit(int(inputs["unit_id"])).name_en
    else:
        scope_units = d.org.all_ids()
        scope_label = "whole government"
    bud = d.budget(scope_units)
    category = inputs.get("category")
    cats = [category] if category else [c for c in bud if not (protect_payroll and c == "payroll")]
    base_total = sum(bud[c]["allocated"] for c in bud if (not category or c == category))
    target = base_total * pct
    cuttable = {c: max(bud[c]["allocated"] - bud[c]["spent"] - bud[c]["committed"], 0.0) for c in cats if c in bud}
    pool = sum(cuttable.values())
    feasible = target <= pool + 0.5
    actual = min(target, pool)
    by_cat = {c: (actual * v / pool if pool else 0.0) for c, v in cuttable.items()}

    # capital cut defers the lowest-priority projects first (strategic and nearly finished projects protected)
    capital_cut = by_cat.get("capital", 0.0) + by_cat.get("programs", 0.0)
    projects = sorted(d.projects(scope_units), key=lambda p: (p.strategic, float(p.progress) >= 70, p.priority_score))
    deferred, freed = [], 0.0
    for p in projects:
        if freed >= capital_cut:
            break
        if p.strategic or float(p.progress) >= 70:
            continue
        deferred.append(_proj(p))
        freed += _f(p.remaining_commitment)
    svc = d.services(scope_units)
    opsmaint_alloc = sum(bud.get(c, {}).get("allocated", 0) for c in ("operations", "maintenance"))
    opsmaint_cut = by_cat.get("operations", 0.0) + by_cat.get("maintenance", 0.0)
    ops_pct = opsmaint_cut / opsmaint_alloc if opsmaint_alloc else 0
    levels = {}
    for lvl in LEVELS:
        a = {k: v[lvl] for k, v in av.items()}
        sla_drop = ops_pct * 10 * a["sla_elasticity"] / 100
        levels[lvl] = {"savings_this_year": r0(actual),
                       "estimated_sla_after": None if svc["sla"] is None else round(max(svc["sla"] - sla_drop, 0), 3),
                       "sla_change_points": round(-sla_drop * 100, 1),
                       "future_maintenance_cost": r0(by_cat.get("maintenance", 0) * a["maintenance_backlog_factor"])}
    districts: dict[Any, int] = {}
    for p in deferred:
        districts[p["district_id"]] = districts.get(p["district_id"], 0) + 1
    risks = []
    if not feasible:
        risks.append({"level": "high", "en": f"Only {_m(pool)} is uncommitted; a {pct:.0%} cut ({_m(target)}) cannot be met this year without breaking commitments.",
                      "ar": f"المبلغ غير الملتزم به {_m(pool)} فقط؛ لا يمكن تحقيق تخفيض {pct:.0%} ({_m(target)}) هذا العام دون الإخلال بالالتزامات."})
    if freed < capital_cut and capital_cut > 0:
        risks.append({"level": "medium", "en": "Deferring non-strategic projects does not free enough capital; strategic projects would be touched.",
                      "ar": "تأجيل المشاريع غير الاستراتيجية لا يكفي؛ سيمتد التخفيض إلى مشاريع استراتيجية."})
    if by_cat.get("maintenance"):
        risks.append({"level": "medium", "en": "Cutting maintenance usually defers cost rather than removing it.",
                      "ar": "تخفيض الصيانة يؤجل التكلفة غالباً ولا يلغيها."})
    return {
        "headline": {"en": f"A {pct:.0%} cut for {scope_label} saves {_m(actual)} this year and defers {len(deferred)} project(s).",
                     "ar": f"تخفيض {pct:.0%} يوفر {_m(actual)} هذا العام ويؤجل {len(deferred)} مشروعاً."},
        "financial": levels,
        "administrative": {"scope": scope_label, "budget_in_scope": r0(base_total), "target_cut": r0(target),
                           "uncommitted_available": r0(pool), "feasible_this_year": feasible,
                           "cut_by_category": {k: r0(v) for k, v in by_cat.items()},
                           "payroll_protected": protect_payroll},
        "operational": {"sla_now": svc["sla"], "operations_cut_pct": round(ops_pct, 3),
                        "projects_deferred": deferred, "capital_freed_by_deferrals": r0(freed),
                        "deferred_projects_by_district": districts},
        "risks": risks,
        "plan_template": None,
    }


def simulate_new_unit(d: Data, inputs: dict, av: dict) -> dict:
    staffing = inputs.get("staffing") or []
    if not staffing:
        raise SimulationError("staffing is required: [{title, count, monthly_salary?, management?}]")
    everyone = d.payroll(d.org.all_ids())
    heads = sum(int(s.get("count", 0)) for s in staffing)
    monthly = 0.0
    for s in staffing:
        default = everyone["mgmt_avg_monthly"] if s.get("management") else everyone["avg_monthly"]
        monthly += int(s.get("count", 0)) * float(s.get("monthly_salary") or default or 12000)
    payroll = monthly * 12
    transfers = []
    offset = 0.0
    for t in inputs.get("transfer_from") or []:
        fam = d.family(int(t["unit_id"]))
        b = d.budget(fam)
        share = float(t.get("share", 0))
        amount = sum(v["allocated"] for v in b.values()) * share
        offset += amount
        transfers.append({"unit_id": int(t["unit_id"]), "share": share, "budget_moved": r0(amount)})
    total_budget = d.total_budget()
    levels = {}
    for lvl in LEVELS:
        a = {k: v[lvl] for k, v in av.items()}
        annual = payroll * (1 + a["operations_ratio"])
        setup = heads * a["setup_cost_per_head"]
        ramp = min(a["ramp_up_months"], 12) / 12
        first_year = annual * (1 - ramp / 2) + setup
        levels[lvl] = {"annual_cost_full_operation": r0(annual), "one_off_setup": r0(setup),
                       "first_year_cost": r0(first_year), "net_new_annual_cost": r0(annual - offset),
                       "share_of_total_budget": round((annual - offset) / total_budget, 4) if total_budget else None,
                       "months_to_full_operation": a["ramp_up_months"]}
    base = levels["base"]
    name_en = inputs.get("name_en", "New unit")
    return {
        "headline": {"en": f"{name_en}: about {_m(base['annual_cost_full_operation'])} a year at full operation "
                           f"({base['share_of_total_budget'] or 0:.1%} of the budget net of transfers), plus {_m(base['one_off_setup'])} to set up.",
                     "ar": f"{inputs.get('name_ar', 'الجهة الجديدة')}: نحو {_m(base['annual_cost_full_operation'])} سنوياً عند التشغيل الكامل، "
                           f"إضافة إلى {_m(base['one_off_setup'])} للتأسيس."},
        "financial": levels,
        "administrative": {"positions": heads, "annual_payroll": r0(payroll), "transfers": transfers,
                           "units_added": 1},
        "operational": {"note_en": "Operational impact depends on the functions transferred; link the mandate to existing service types.",
                        "note_ar": "يعتمد الأثر التشغيلي على الاختصاصات المنقولة؛ اربط الاختصاص بأنواع الخدمات القائمة."},
        "risks": [{"level": "medium", "en": "Overlapping mandates with existing units unless functions are formally transferred.",
                   "ar": "تداخل الاختصاصات مع الجهات القائمة ما لم تُنقل الاختصاصات رسمياً."}],
        "plan_template": None,
    }


SIMULATORS = {"merge": simulate_merge, "corporatize": simulate_corporatize, "budget_cut": simulate_budget_cut,
              "new_unit": simulate_new_unit}


def run(db: Session, kind: str, inputs: dict, overrides: dict | None = None) -> dict:
    if kind not in SIMULATORS:
        raise SimulationError(f"unknown scenario kind {kind!r}; choose one of {list(SIMULATORS)}")
    listed, values = _assumptions(kind, overrides)
    d = Data(db)
    try:
        result = SIMULATORS[kind](d, inputs, values)
    except (KeyError, TypeError) as e:
        raise SimulationError(f"missing or invalid input: {e}") from None
    result.update({
        "kind": kind, "inputs": inputs, "assumptions": listed, "sources": d.sources, "fiscal_year": d.year,
        "data_as_of": date.today().isoformat(),
        "caveats": {"en": "Estimates from current data and the listed assumptions. Not a forecast and not a decision.",
                    "ar": "تقديرات مبنية على البيانات الحالية والافتراضات المذكورة. ليست تنبؤاً ولا قراراً."},
    })
    return result


# ---------------------------------------------------------------- formatting helpers
def _m(x: float) -> str:
    x = float(x)
    if abs(x) >= 1_000_000:
        return f"{x / 1_000_000:,.1f}M"
    if abs(x) >= 1_000:
        return f"{x / 1_000:,.0f}K"
    return f"{x:,.0f}"


def _pcts(d: dict) -> str:
    return ", ".join(f"{k} {v:.0%}" for k, v in d.items())


def _sla_weighted(svc: dict, dip_points: float) -> float | None:
    closed = sum(s["closed"] for s in svc.values())
    if not closed:
        return None
    w = sum((s["sla"] or 0) * s["closed"] for s in svc.values()) / closed
    return round(max(w - dip_points / 100, 0), 3)


def _proj(p: Project) -> dict:
    return {"id": p.id, "code": p.code, "name_ar": p.name_ar, "name_en": p.name_en, "unit_id": p.unit_id,
            "district_id": p.district_id, "strategic": p.strategic, "progress": float(p.progress),
            "priority_score": p.priority_score, "remaining_commitment": r0(_f(p.remaining_commitment))}


__all__ = ["Decimal", "KIND_META", "ASSUMPTIONS", "run", "SimulationError"]
