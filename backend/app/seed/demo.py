"""DEMO DATA – a fictional government ("Green Valley Governorate / محافظة الوادي الأخضر").

Everything here is invented: names, people, figures, places. Coordinates are synthetic polygons in an
unpopulated area and do not correspond to any real districts. The government profile is flagged
is_demo=True and the UI shows a permanent banner. The loader refuses to run on a database that already
holds a non-demo government.

Run:  python -m app.cli seed-demo
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.companies.models import Company, CompanyFinancials
from app.core import audit
from app.core.models import (
    FiscalYear,
    GovernmentProfile,
    Role,
    RoleAssignment,
    RolePermission,
    User,
)
from app.core.registry import all_permissions
from app.core.security import hash_password
from app.core.service import bootstrap
from app.finance.models import BudgetLine, MonthlySpend, Revenue
from app.hr.models import Employee, Position
from app.memory.models import Decision, DecisionLink, DecisionOutcome, Directive, Lesson
from app.ops.models import District, Facility, Incident, IncidentUpdate, ServiceRequest, ServiceType, Violation
from app.org.models import OrgUnit, OrgUnitType
from app.projects.models import Project
from app.restructuring import engine
from app.restructuring.models import RestructuringOperation, RestructuringPlan

DEMO_PASSWORD = "Demo#Valley2026"  # printed by the CLI; change or delete demo users before any real use
YEAR = date.today().year
CENTER = (22.30, 47.10)  # synthetic location, unpopulated area

UNIT_TYPES = [
    ("executive_office", "ديوان الحاكم", "Governor's office", 0, "executive_office"),
    ("ministry", "وزارة محلية", "Local ministry", 10, "administrative"),
    ("agency", "وكالة", "Agency", 20, "administrative"),
    ("directorate", "إدارة عامة", "General directorate", 30, "administrative"),
    ("department", "إدارة", "Department", 40, "administrative"),
    ("section", "قسم", "Section", 50, "administrative"),
    ("authority", "هيئة", "Authority", 15, "authority"),
    ("council", "مجلس", "Council", 5, "council"),
    ("oversight_body", "جهة رقابية", "Oversight body", 15, "independent"),
    ("court", "محكمة محلية", "Local court", 15, "independent"),
]

# code, ar, en, type, parent_code, independence, mandate
UNITS = [
    ("GOV", "ديوان المحافظ", "Office of the Governor", "executive_office", None, "none", "Leadership and coordination of the local government"),
    ("COUNCIL", "المجلس المحلي", "Local Council", "council", None, "none", "Elected council: approves budget, regulations and oversight"),
    ("AUDIT", "هيئة الرقابة والنزاهة", "Audit & Integrity Commission", "oversight_body", "COUNCIL", "oversight", "Independent administrative and financial oversight"),
    ("COURT", "المحكمة المحلية", "Local Court", "court", None, "judicial", "Local judicial functions (judiciary module, phase 5)"),
    ("MUN", "وزارة الخدمات البلدية", "Ministry of Municipal Services", "ministry", "GOV", "none", "Cleanliness, waste, parks, markets and health inspection"),
    ("MUN-CLN", "إدارة نظافة الشوارع", "Street Cleaning Department", "department", "MUN", "none", "Street sweeping and public-space cleaning"),
    ("MUN-WST", "إدارة النفايات", "Waste Management Department", "department", "MUN", "none", "Waste collection, transfer and disposal"),
    ("MUN-PRK", "إدارة الحدائق والمرافق", "Parks & Public Facilities", "department", "MUN", "none", "Parks, playgrounds and public facilities"),
    ("MUN-HLT", "إدارة الرقابة الصحية", "Health Inspection Department", "department", "MUN", "none", "Food safety and shop health inspections"),
    ("WRK", "وزارة الأشغال العامة", "Ministry of Public Works", "ministry", "GOV", "none", "Roads, lighting, building control and public works"),
    ("WRK-RD", "إدارة الطرق", "Roads Department", "department", "WRK", "none", "Road construction and maintenance"),
    ("WRK-LGT", "إدارة الإنارة العامة", "Public Lighting Department", "department", "WRK", "none", "Street lighting"),
    ("WRK-BLD", "إدارة رخص البناء", "Building Permits Department", "department", "WRK", "none", "Building and demolition permits"),
    ("TRN", "وزارة النقل المحلي", "Ministry of Local Transport", "ministry", "GOV", "none", "Traffic engineering, public transport and parking"),
    ("TRN-TRF", "إدارة الهندسة المرورية", "Traffic Engineering Department", "department", "TRN", "none", "Signals, signs, road safety"),
    ("TRN-PT", "إدارة النقل العام", "Public Transport Department", "department", "TRN", "none", "Bus routes and stops"),
    ("FIN", "وزارة المالية المحلية", "Ministry of Local Finance", "ministry", "GOV", "none", "Budget, revenue, procurement and accounts"),
    ("FIN-BDG", "إدارة الميزانية", "Budget Department", "department", "FIN", "none", "Budget preparation and control"),
    ("FIN-REV", "إدارة الإيرادات", "Revenue Department", "department", "FIN", "none", "Fees, licences and local revenue"),
    ("PLN", "وزارة التخطيط والتنمية", "Ministry of Planning & Development", "ministry", "GOV", "none", "Urban, economic and social planning"),
    ("PLN-URB", "إدارة التخطيط العمراني", "Urban Planning Department", "department", "PLN", "none", "Land use and urban plans"),
    ("PLN-ECO", "إدارة التنمية الاقتصادية", "Economic Development Department", "department", "PLN", "none", "Investment and local economy"),
    ("ADM", "وكالة الشؤون الإدارية", "Administrative Affairs Agency", "agency", "GOV", "none", "HR, digital services and support"),
    ("ADM-HR", "إدارة الموارد البشرية", "Human Resources Department", "department", "ADM", "none", "Staff, recruitment, training"),
    ("ADM-DGT", "إدارة التحول الرقمي", "Digital Transformation Department", "department", "ADM", "none", "Systems and e-services"),
]

# key, ar, en, unit, sla_days, fee, weight, on_time_rate, kind
SERVICE_TYPES = [
    ("waste_collection", "جمع النفايات", "Waste collection", "MUN-WST", 2, 0, 22, 0.86, "request"),
    ("street_cleaning", "نظافة الشوارع", "Street cleaning", "MUN-CLN", 3, 0, 14, 0.72, "request"),
    ("illegal_dumping", "بلاغ رمي مخلفات", "Illegal dumping report", "MUN-CLN", 3, 0, 8, 0.64, "report"),
    ("pothole", "إصلاح حفر الطرق", "Pothole repair", "WRK-RD", 7, 0, 12, 0.58, "request"),
    ("street_light", "إصلاح الإنارة", "Street-light repair", "WRK-LGT", 3, 0, 10, 0.91, "request"),
    ("building_permit", "رخصة بناء", "Building permit", "WRK-BLD", 20, 1500, 6, 0.69, "request"),
    ("demolition_permit", "رخصة هدم", "Demolition permit", "WRK-BLD", 15, 800, 1, 0.74, "request"),
    ("park_maintenance", "صيانة الحدائق", "Park maintenance", "MUN-PRK", 7, 0, 4, 0.83, "request"),
    ("shop_inspection", "شكوى صحية على منشأة", "Health complaint about a shop", "MUN-HLT", 5, 0, 4, 0.79, "complaint"),
    ("traffic_signal", "عطل إشارة مرورية", "Traffic signal fault", "TRN-TRF", 2, 0, 3, 0.88, "report"),
    ("bus_service", "شكوى النقل العام", "Public transport complaint", "TRN-PT", 10, 0, 3, 0.66, "complaint"),
    ("general_complaint", "شكوى عامة", "General complaint", "GOV", 10, 0, 3, 0.62, "complaint"),
]

DISTRICTS = [
    ("D01", "حي الواحة", "Al-Waha", 48000), ("D02", "حي النخيل", "Al-Nakheel", 61000),
    ("D03", "حي الصفا", "Al-Safa", 39000), ("D04", "حي الروضة", "Al-Rawdah", 72000),
    ("D05", "حي المروج", "Al-Muruj", 55000), ("D06", "حي الشروق", "Al-Shuruq", 33000),
    ("D07", "حي الريان", "Al-Rayyan", 44000), ("D08", "حي السلام", "Al-Salam", 67000),
    ("D09", "حي البساتين", "Al-Basateen", 28000),
]

FIRST = ["عبدالله", "محمد", "خالد", "سعود", "فهد", "نورة", "سارة", "ريم", "هند", "عبدالرحمن", "ماجد", "تركي", "لمى",
         "منيرة", "سلطان", "فيصل", "عبير", "أحمد", "يوسف", "مها"]
LAST = ["الحربي", "القحطاني", "الشمري", "العتيبي", "الدوسري", "الزهراني", "الغامدي", "المطيري", "السبيعي", "العنزي",
        "الرشيدي", "البقمي", "الشهري", "العمري", "التميمي"]


def _poly(cx: float, cy: float, w: float, h: float, rng: random.Random) -> str:
    jit = lambda: rng.uniform(-0.004, 0.004)  # noqa: E731
    pts = [(cx - w + jit(), cy - h + jit()), (cx + w + jit(), cy - h + jit()), (cx + w + jit(), cy + h + jit()),
           (cx - w + jit(), cy + h + jit())]
    pts.append(pts[0])
    return "SRID=4326;MULTIPOLYGON(((" + ",".join(f"{x:.6f} {y:.6f}" for x, y in pts) + ")))"


def _pt(lon: float, lat: float) -> str:
    return f"SRID=4326;POINT({lon:.6f} {lat:.6f})"


def seed(db: Session) -> dict:
    existing = db.scalar(select(GovernmentProfile))
    if existing and not existing.is_demo:
        raise RuntimeError("This database holds a real government profile. Demo data will not be loaded.")
    if existing:
        raise RuntimeError("Demo data already loaded.")
    rng = random.Random(2026)
    bootstrap(db)
    now = datetime.now(UTC)

    db.add(GovernmentProfile(name_ar="محافظة الوادي الأخضر (بيانات تجريبية)", name_en="Green Valley Governorate (demo data)",
                             gov_type="governorate", level="regional", selection_model="mixed",
                             jurisdictions=["municipal_services", "public_works", "transport", "planning",
                                            "local_finance", "local_companies"],
                             fiscal_year_start_month=1, currency="SAR", default_locale="ar", is_demo=True))
    for y, st in ((YEAR - 1, "closed"), (YEAR, "open"), (YEAR + 1, "planning")):
        db.add(FiscalYear(year=y, status=st, starts_on=date(y, 1, 1)))
    for key, ar, en, rank, kind in UNIT_TYPES:
        db.add(OrgUnitType(key=key, name_ar=ar, name_en=en, rank=rank, kind=kind))
    db.flush()

    units: dict[str, OrgUnit] = {}
    for code, ar, en, typ, parent, indep, mandate in UNITS:
        u = OrgUnit(code=code, name_ar=ar, name_en=en, type_key=typ, independence=indep, mandate=mandate,
                    admin_parent_id=units[parent].id if parent else None,
                    financial_parent_id=units[parent].id if parent else None,
                    oversight_parent_id=None, established_on=date(2015, 1, 1))
        db.add(u)
        db.flush()
        units[code] = u
    for code, u in units.items():  # executive units are overseen by the audit commission
        if u.independence == "none" and code not in ("COUNCIL",):
            u.oversight_parent_id = units["AUDIT"].id
    units["AUDIT"].financial_parent_id = units["COUNCIL"].id

    # ---------------- districts & facilities
    districts: dict[str, District] = {}
    cx0, cy0 = CENTER[1], CENTER[0]
    for i, (code, ar, en, pop) in enumerate(DISTRICTS):
        col, row = i % 3, i // 3
        cx, cy = cx0 + (col - 1) * 0.06, cy0 + (1 - row) * 0.05
        d = District(code=code, name_ar=ar, name_en=en, population=pop, area_km2=Decimal("28.5"),
                     geom=_poly(cx, cy, 0.029, 0.024, rng))
        db.add(d)
        db.flush()
        d._c = (cx, cy)  # type: ignore[attr-defined]
        districts[code] = d

    def rand_point(d: District) -> str:
        cx, cy = d._c  # type: ignore[attr-defined]
        return _pt(cx + rng.uniform(-0.022, 0.022), cy + rng.uniform(-0.018, 0.018))

    fac = [("school", "مدرسة", "School", 22), ("hospital", "مستشفى", "Hospital", 3), ("clinic", "مركز صحي", "Clinic", 9),
           ("park", "حديقة", "Park", 14), ("service_center", "مركز خدمات", "Service centre", 6),
           ("police_station", "مركز شرطة", "Police station", 5)]
    dlist = list(districts.values())
    for kind, ar, en, n in fac:
        for k in range(n):
            d = rng.choice(dlist)
            db.add(Facility(kind=kind, name_ar=f"{ar} {d.name_ar.replace('حي ', '')} {k + 1}",
                            name_en=f"{en} {d.name_en} {k + 1}", district_id=d.id,
                            unit_id=units["MUN-PRK"].id if kind == "park" else None,
                            capacity=rng.randint(200, 1500) if kind == "school" else None, geom=rand_point(d)))

    # ---------------- positions, employees, budgets
    staffing = {"GOV": 18, "COUNCIL": 9, "AUDIT": 14, "COURT": 12, "MUN": 10, "MUN-CLN": 64, "MUN-WST": 58,
                "MUN-PRK": 31, "MUN-HLT": 22, "WRK": 9, "WRK-RD": 46, "WRK-LGT": 19, "WRK-BLD": 27, "TRN": 8,
                "TRN-TRF": 21, "TRN-PT": 17, "FIN": 7, "FIN-BDG": 15, "FIN-REV": 18, "PLN": 7, "PLN-URB": 16,
                "PLN-ECO": 11, "ADM": 6, "ADM-HR": 14, "ADM-DGT": 12}
    emp_no = 1000
    for code, n in staffing.items():
        u = units[code]
        head = Position(unit_id=u.id, title_ar=f"مدير {u.name_ar}", title_en=f"Head of {u.name_en}", grade="L1",
                        is_management=True, is_head=True)
        db.add(head)
        db.flush()
        mgmt_n = max(1, n // 9)
        for k in range(n):
            if k == 0:
                pos, salary = head, rng.randint(26000, 34000)
            else:
                is_m = k <= mgmt_n
                pos = Position(unit_id=u.id, title_ar="رئيس قسم" if is_m else "موظف", title_en="Section chief" if is_m else "Officer",
                               grade="L2" if is_m else rng.choice(["L3", "L4", "L5"]), is_management=is_m,
                               reports_to_id=head.id)
                db.add(pos)
                db.flush()
                salary = rng.randint(15000, 21000) if is_m else rng.randint(7000, 13500)
            emp_no += 1
            db.add(Employee(employee_no=f"E{emp_no}", full_name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                            position_id=pos.id, unit_id=u.id, monthly_salary=Decimal(salary),
                            hire_date=date(rng.randint(2008, 2024), rng.randint(1, 12), 1)))
    db.flush()

    elapsed = (date.today() - date(YEAR, 1, 1)).days / 365
    month_count = date.today().month
    for code, u in units.items():
        payroll = sum(float(e.monthly_salary) for e in db.scalars(select(Employee).where(Employee.unit_id == u.id))) * 12
        cats = {"payroll": payroll, "operations": payroll * rng.uniform(0.25, 0.5)}
        if code in ("MUN-CLN", "MUN-WST", "MUN-PRK", "WRK-RD", "WRK-LGT", "TRN-TRF"):
            cats["maintenance"] = payroll * rng.uniform(0.3, 0.8)
        if code in ("WRK-RD", "WRK-LGT", "MUN-PRK", "TRN-PT", "PLN-URB", "TRN-TRF"):
            cats["capital"] = rng.choice([18e6, 24e6, 9e6, 32e6])
        if code in ("PLN-ECO", "ADM-DGT"):
            cats["programs"] = rng.choice([4e6, 6.5e6])
        for cat, amount in cats.items():
            pace = {"payroll": 1.0, "capital": rng.uniform(0.45, 0.85)}.get(cat, rng.uniform(0.7, 1.0))
            alloc = Decimal(round(amount, -3))
            spent = Decimal(round(float(alloc) * elapsed * pace, -2))
            committed = Decimal(round(float(alloc - spent) * rng.uniform(0.1, 0.4), -2)) if cat != "payroll" else Decimal(0)
            line = BudgetLine(year=YEAR, unit_id=u.id, category=cat, allocated=alloc, spent=spent, committed=committed)
            prev = BudgetLine(year=YEAR - 1, unit_id=u.id, category=cat, allocated=Decimal(round(float(alloc) * 0.95, -3)),
                              spent=Decimal(round(float(alloc) * 0.95 * rng.uniform(0.88, 0.99), -2)), status="closed",
                              closed_reason="fiscal year closed")
            db.add_all([line, prev])
            db.flush()
            for m in range(1, month_count + 1):
                share = float(spent) / month_count * rng.uniform(0.8, 1.2)
                db.add(MonthlySpend(line_id=line.id, month=date(YEAR, m, 1), amount=Decimal(round(share, -2))))
    for src, planned, rate in (("building_fees", 9.5e6, 0.82), ("commercial_licences", 14e6, 0.9), ("rents", 6e6, 0.95),
                               ("fines", 3.2e6, 0.61), ("central_transfer", 310e6, 0.92)):
        db.add(Revenue(year=YEAR, unit_id=units["FIN-REV"].id, source=src, planned=Decimal(planned),
                       actual=Decimal(round(planned * elapsed * rate, -3))))

    # ---------------- companies
    comps = [
        Company(name_ar="شركة مياه الوادي", name_en="Valley Water Company", relationship="wholly_owned", legal_form="Closed JSC",
                activity="Water distribution", ownership_pct=Decimal(100), capital=Decimal(120e6),
                supervising_unit_id=units["FIN"].id, board=[{"name": "رئيس المجلس", "role": "chair"}], founded_on=date(2017, 3, 1)),
        Company(name_ar="شركة الوادي للتطوير", name_en="Valley Development Co.", relationship="joint", legal_form="JSC",
                activity="Real-estate & investment", ownership_pct=Decimal(51), capital=Decimal(200e6),
                supervising_unit_id=units["PLN"].id, founded_on=date(2019, 6, 1)),
        Company(name_ar="شركة البناء الحديث للمقاولات", name_en="Modern Building Contracting", relationship="contractor",
                legal_form="LLC", activity="Road & building works", ownership_pct=Decimal(0), supervising_unit_id=units["WRK"].id),
        Company(name_ar="شركة النقل الذكي", name_en="Smart Transit Operations", relationship="concession", legal_form="LLC",
                activity="Bus operations concession", ownership_pct=Decimal(0), supervising_unit_id=units["TRN"].id),
    ]
    db.add_all(comps)
    db.flush()
    for c in comps:
        for y in (YEAR - 2, YEAR - 1):
            rev = rng.uniform(20e6, 90e6)
            db.add(CompanyFinancials(company_id=c.id, year=y, revenue=Decimal(round(rev, -3)),
                                     expenses=Decimal(round(rev * rng.uniform(0.82, 1.05), -3)),
                                     government_payments=Decimal(round(rev * rng.uniform(0.1, 0.6), -3)),
                                     employees=rng.randint(60, 400)))

    # ---------------- service requests (12 months, district-located)
    types: dict[str, ServiceType] = {}
    for key, ar, en, ucode, sla, fee, *_ in SERVICE_TYPES:
        t = ServiceType(key=key, name_ar=ar, name_en=en, owning_unit_id=units[ucode].id, sla_days=sla, fee=Decimal(fee))
        db.add(t)
        db.flush()
        types[key] = t
    weights = [s[6] for s in SERVICE_TYPES]
    # some districts generate more requests and get worse service (development gap)
    dweights = [1.0, 1.3, 0.8, 1.4, 1.1, 0.9, 1.0, 1.6, 0.7]
    ref_n = 0
    for _ in range(5200):
        spec = rng.choices(SERVICE_TYPES, weights=weights, k=1)[0]
        key, _ar, _en, ucode, sla, _fee, _w, on_time, kind = spec
        d = rng.choices(dlist, weights=dweights, k=1)[0]
        created = now - timedelta(days=rng.uniform(0, 365) ** 1.05 if rng.random() < 0.97 else rng.uniform(0, 2))
        created = min(created, now - timedelta(minutes=5))
        due = created + timedelta(days=sla)
        penalty = 0.12 if d.code in ("D08", "D04") else 0
        closed_at = status = None
        if due < now or rng.random() < 0.6:
            if rng.random() < 0.93 or due > now:
                late = rng.random() > (on_time - penalty)
                closed_at = due + timedelta(days=rng.uniform(0.5, sla * 1.5)) if late else created + timedelta(days=rng.uniform(0.2, sla))
                if closed_at > now:
                    closed_at = None
        status = "closed" if closed_at else rng.choice(["open", "in_progress"])
        ref_n += 1
        db.add(ServiceRequest(ref=f"SR-{created:%y}{ref_n:06d}", type_id=types[key].id, kind=kind, status=status,
                              priority=rng.choices(["low", "medium", "high"], weights=[3, 5, 2])[0],
                              unit_id=units[ucode].id, district_id=d.id, created_at=created, due_at=due,
                              closed_at=closed_at, satisfaction=rng.choices([5, 4, 3, 2, 1], weights=[4, 4, 2, 1, 1])[0]
                              if closed_at and rng.random() < 0.5 else None, geom=rand_point(d),
                              description=f"{_ar} – {d.name_ar}"))

    # ---------------- projects
    proj_specs = [
        ("PRJ-01", "طريق الوادي الدائري – المرحلة الثانية", "Valley Ring Road – Phase 2", "WRK-RD", "D04", 210e6, True, 0.55, 0.71),
        ("PRJ-02", "تأهيل شوارع حي السلام", "Al-Salam street rehabilitation", "WRK-RD", "D08", 38e6, False, 0.32, 0.6),
        ("PRJ-03", "إنارة الطرق الرئيسية بتقنية LED", "LED street lighting – main roads", "WRK-LGT", "D02", 24e6, True, 0.81, 0.78),
        ("PRJ-04", "حديقة البساتين المركزية", "Al-Basateen Central Park", "MUN-PRK", "D09", 17e6, False, 0.4, 0.45),
        ("PRJ-05", "محطة نقل النفايات الشمالية", "North waste transfer station", "MUN-WST", "D01", 46e6, True, 0.25, 0.5),
        ("PRJ-06", "مسارات الحافلات السريعة", "Bus rapid transit corridors", "TRN-PT", "D05", 95e6, True, 0.18, 0.35),
        ("PRJ-07", "تقاطعات ذكية – 12 إشارة", "Smart junctions – 12 signals", "TRN-TRF", "D04", 14e6, False, 0.66, 0.7),
        ("PRJ-08", "منصة الخدمات الإلكترونية الموحدة", "Unified e-services platform", "ADM-DGT", None, 11e6, True, 0.58, 0.62),
        ("PRJ-09", "تصريف مياه الأمطار – حي الروضة", "Storm drainage – Al-Rawdah", "WRK-RD", "D04", 52e6, True, 0.3, 0.52),
        ("PRJ-10", "مخطط استعمالات الأراضي 2040", "Land-use plan 2040", "PLN-URB", None, 6e6, True, 0.7, 0.75),
        ("PRJ-11", "ممرات مشاة حي الشروق", "Al-Shuruq pedestrian walkways", "WRK-RD", "D06", 8e6, False, 0.9, 0.92),
        ("PRJ-12", "حاضنة المشاريع الصغيرة", "Small business incubator", "PLN-ECO", "D02", 9e6, False, 0.2, 0.4),
        ("PRJ-13", "ملاعب الأحياء – 6 ملاعب", "Neighbourhood sports grounds (6)", "MUN-PRK", "D07", 12e6, False, 0.5, 0.55),
        ("PRJ-14", "صيانة الجسور والأنفاق", "Bridges & tunnels maintenance", "WRK-RD", "D05", 21e6, False, 0.45, 0.48),
        ("PRJ-15", "مواقف السيارات متعددة الطوابق", "Multi-storey car park", "TRN-PT", "D03", 33e6, False, 0.1, 0.3),
    ]
    contractor = comps[2]
    for code, ar, en, ucode, dcode, cost, strategic, progress, planned in proj_specs:
        d = districts.get(dcode) if dcode else None
        start = date(YEAR - rng.choice([0, 1, 1, 2]), rng.randint(1, 9), 1)
        end = start + timedelta(days=rng.randint(420, 900))
        delay = 0 if planned - progress < 0.1 else rng.randint(60, 260)
        actual = cost * progress * rng.uniform(0.95, 1.25)
        db.add(Project(code=code, name_ar=ar, name_en=en, unit_id=units[ucode].id, district_id=d.id if d else None,
                       contractor_company_id=contractor.id if ucode.startswith("WRK") else None,
                       sector="infrastructure" if ucode.startswith(("WRK", "TRN", "MUN")) else "development",
                       planned_cost=Decimal(cost), actual_cost=Decimal(round(actual, -3)),
                       remaining_commitment=Decimal(round(cost * (1 - progress) * 0.35, -3)),
                       planned_start=start, planned_end=end, forecast_end=end + timedelta(days=delay),
                       progress=Decimal(round(progress * 100, 1)), planned_progress=Decimal(round(planned * 100, 1)),
                       status="in_progress", strategic=strategic, priority_score=rng.randint(35, 95) if not strategic else rng.randint(70, 98),
                       geom=rand_point(d) if d else _pt(cx0, cy0)))

    # ---------------- violations & incidents
    for _ in range(170):
        d = rng.choices(dlist, weights=dweights, k=1)[0]
        kind = rng.choices(["illegal_dumping", "building", "encroachment", "health", "signage"], weights=[5, 3, 2, 2, 1])[0]
        created = now - timedelta(days=rng.uniform(0, 120))
        st = rng.choices(["open", "confirmed", "resolved", "dismissed"], weights=[3, 3, 5, 1])[0]
        db.add(Violation(kind=kind, status=st, district_id=d.id, created_at=created,
                         source=rng.choice(["inspection", "citizen", "ai_detection"]),
                         unit_id=units["MUN-CLN"].id if kind == "illegal_dumping" else units["WRK-BLD"].id,
                         resolved_at=created + timedelta(days=5) if st == "resolved" else None, geom=rand_point(d)))
    incidents = [
        ("INC-01", "تجمع مياه أمطار وإغلاق جزئي لطريق", "Rainwater flooding, partial road closure", "flood", 3, "active", "WRK-RD", "D04", 6),
        ("INC-02", "انقطاع إنارة في عدة شوارع", "Street-lighting outage across several streets", "outage", 2, "monitoring", "WRK-LGT", "D08", 20),
        ("INC-03", "حريق في موقع تجميع نفايات", "Fire at a waste collection point", "fire", 3, "resolved", "MUN-WST", "D01", 400),
    ]
    for ref, ar, en, cat, sev, st, ucode, dcode, hours in incidents:
        d = districts[dcode]
        i = Incident(ref=f"{ref}-{YEAR}", title=f"{ar} / {en}", category=cat, severity=sev, status=st,
                     lead_unit_id=units[ucode].id, district_id=d.id, started_at=now - timedelta(hours=hours),
                     resolved_at=now - timedelta(hours=hours - 30) if st == "resolved" else None, geom=rand_point(d))
        db.add(i)
        db.flush()
        db.add(IncidentUpdate(incident_id=i.id, at=i.started_at, note="Incident opened / فتح البلاغ", status="active"))
        db.add(IncidentUpdate(incident_id=i.id, at=i.started_at + timedelta(hours=2),
                              note="Teams deployed, traffic diverted / نشر الفرق وتحويل الحركة"))

    # ---------------- roles & users
    perms = {p.key for _, p in all_permissions()}
    read = {p for p in perms if p.endswith(".read") and p not in ("hr.sensitive.read", "police.read", "judiciary.read",
                                                                   "audit.read")}
    roles_spec = {
        "governor": ("الحاكم المحلي", "Governor", read | {"dashboard.executive", "org.restructure.approve", "decision.approve",
                     "directive.issue", "simulator.run", "advisor.use", "memory.write", "admin.delegate",
                     "ops.incident.manage", "hr.sensitive.read"}, "executive"),
        "deputy_governor": ("نائب الحاكم", "Deputy governor", read | {"dashboard.executive", "org.restructure.draft",
                            "simulator.run", "advisor.use", "memory.write", "directive.issue", "admin.delegate"}, "executive"),
        "minister": ("وزير / رئيس جهة", "Minister / head of body", {"org.read", "hr.read", "finance.read", "services.read",
                     "projects.read", "ops.read", "memory.read", "memory.write", "directive.update", "simulator.run",
                     "advisor.use", "org.restructure.draft", "admin.delegate", "projects.manage",
                     "services.manage"}, "executive"),
        "finance_minister": ("وزير المالية", "Finance minister", {"org.read", "finance.read", "finance.manage", "hr.read",
                             "hr.sensitive.read", "projects.read", "companies.read", "memory.read", "memory.write",
                             "simulator.run", "advisor.use", "dashboard.executive", "directive.update"}, "executive"),
        "planner": ("مخطط", "Planner", {"org.read", "projects.read", "services.read", "ops.read", "finance.read",
                    "memory.read", "simulator.run", "advisor.use"}, "executive"),
        "structure_officer": ("مسؤول التطوير التنظيمي", "Organisational development officer", {"org.read", "hr.read",
                              "finance.read", "org.restructure.draft", "org.restructure.execute", "simulator.run",
                              "memory.read", "memory.write", "advisor.use"}, "executive"),
        "ops_operator": ("مشغل مركز العمليات", "Operations center operator", {"ops.read", "services.read", "projects.read",
                         "ops.incident.manage", "org.read"}, "executive"),
        "auditor": ("مدقق", "Auditor", read | {"audit.read", "advisor.logs", "hr.sensitive.read", "advisor.use"}, "oversight"),
        "council_member": ("عضو مجلس محلي", "Council member", {"org.read", "finance.read", "projects.read", "services.read",
                           "memory.read", "dashboard.executive", "ops.read", "companies.read"}, "executive"),
        "system_admin": ("مسؤول النظام", "System administrator", {"admin.users", "admin.roles", "admin.modules",
                         "admin.settings", "org.read", "org.manage_types", "audit.read", "gis.manage"}, "executive"),
        "judge": ("قاضٍ", "Judge", {"org.read", "memory.read"}, "judicial"),
    }
    roles: dict[str, Role] = {}
    for key, (ar, en, ps, domain) in roles_spec.items():
        r = Role(key=key, name_ar=ar, name_en=en, is_system=key in ("system_admin", "governor"), domain=domain,
                 require_mfa=False, permissions=[RolePermission(permission_key=k) for k in sorted(ps & perms)])
        db.add(r)
        roles[key] = r
    db.flush()
    pw = hash_password(DEMO_PASSWORD)
    people = [
        ("governor", "سعود بن عبدالله الوادي", "governor", None, True),
        ("deputy", "نورة الشمري", "deputy_governor", None, False),
        ("works", "خالد الحربي", "minister", "WRK", True),
        ("municipal", "ريم القحطاني", "minister", "MUN", True),
        ("transport", "فهد الدوسري", "minister", "TRN", True),
        ("finance", "ماجد العتيبي", "finance_minister", None, False),
        ("planner", "هند الزهراني", "planner", None, False),
        ("orgdev", "سلطان المطيري", "structure_officer", None, False),
        ("ops", "يوسف العنزي", "ops_operator", None, False),
        ("auditor", "عبير السبيعي", "auditor", None, False),
        ("council", "أحمد التميمي", "council_member", None, False),
        ("admin", "مسؤول النظام", "system_admin", None, False),
        ("judge", "القاضي فيصل الرشيدي", "judge", "COURT", True),
    ]
    users: dict[str, User] = {}
    for uname, full, role, scope, head in people:
        u = User(username=uname, full_name=full, password_hash=pw, locale="ar",
                 home_unit_id=units[scope].id if scope else units["GOV"].id)
        db.add(u)
        db.flush()
        users[uname] = u
        db.add(RoleAssignment(user_id=u.id, role_id=roles[role].id, scope_unit_id=units[scope].id if scope else None,
                              is_unit_head=head and scope is not None, valid_from=now - timedelta(days=400),
                              reason="demo"))
    # governor heads the governor's office
    db.add(RoleAssignment(user_id=users["governor"].id, role_id=roles["minister"].id, scope_unit_id=units["GOV"].id,
                          is_unit_head=True, valid_from=now - timedelta(days=400), reason="demo"))
    db.flush()

    # ---------------- institutional memory
    def decision(title, kind, context, text, rationale, unit_codes, days_ago, outcomes=(), review_in=None, status="approved",
                 proposed="deputy", approved="governor", expected=()):
        n = db.scalar(select(Decision.id).order_by(Decision.id.desc()).limit(1)) or 0
        d = Decision(ref=f"DEC-{YEAR - (1 if days_ago > 340 else 0)}-{n + 1:04d}", title=title, kind=kind, context=context,
                     options=[{"title": "Option chosen", "chosen": True}, {"title": "Status quo", "chosen": False}],
                     decision_text=text, rationale=rationale, expected_outcomes=list(expected), status=status,
                     proposed_by=users[proposed].id, approved_by=users[approved].id if status == "approved" else None,
                     decided_at=now - timedelta(days=days_ago) if status == "approved" else None,
                     review_date=(date.today() + timedelta(days=review_in)) if review_in is not None else None,
                     links=[DecisionLink(entity_type="org_unit", entity_id=units[c].id) for c in unit_codes])
        db.add(d)
        db.flush()
        for metric, exp, act, assess in outcomes:
            db.add(DecisionOutcome(decision_id=d.id, metric=metric, expected=exp, actual=act, assessment=assess,
                                   recorded_by=users["planner"].id, at=now - timedelta(days=max(days_ago - 200, 5))))
        return d

    decision("إسناد صيانة الإنارة لعقد أداء", "operational", "Repeated lighting outages; in-house crews short of staff.",
             "Street-lighting maintenance contracted under a performance-based contract with 48-hour repair SLA.",
             "Contractor capacity and penalties tied to repair time.", ["WRK-LGT"], 520,
             outcomes=[("Repairs within SLA", "85%", "91%", "achieved"), ("Annual cost change", "-5%", "-3%", "partial")],
             expected=[{"metric": "Repairs within SLA", "baseline": "63%", "target": "85%", "by": f"{YEAR - 1}-06"}])
    decision("رفع رسوم رخص البناء 10%", "financial", "Permit processing costs exceeded fee revenue.",
             "Building-permit fees increased by 10% from January.", "Cost recovery; benchmark with neighbouring governorates.",
             ["WRK-BLD", "FIN-REV"], 410, outcomes=[("Permit fee revenue", "+10%", "+4%", "partial"),
                                                    ("Applications volume", "stable", "-6%", "not_achieved")])
    decision("دمج قسمي الصيانة الوقائية والطارئة في إدارة الطرق", "structural", "Two maintenance sections duplicated dispatch.",
             "Merge preventive and emergency maintenance into one roads maintenance section.", "Single dispatch, fewer idle crews.",
             ["WRK-RD"], 300, outcomes=[("Pothole repair SLA", "75%", "58%", "not_achieved")],
             expected=[{"metric": "Pothole repair SLA", "baseline": "61%", "target": "75%", "by": f"{YEAR}-06"}])
    decision("اعتماد خطة تصريف مياه الأمطار لحي الروضة", "development", "Flooding events in Al-Rawdah three winters in a row.",
             "Approve the storm drainage project PRJ-09 as strategic.", "Highest flood frequency and population density.",
             ["WRK-RD", "PLN-URB"], 240, review_in=-10,
             expected=[{"metric": "Flood incidents per season", "baseline": "5", "target": "1", "by": f"{YEAR + 1}-03"}])
    decision("تحويل خدمات النقل العام إلى امتياز تشغيل", "policy", "Bus service quality low; fleet ageing.",
             "Public bus operation granted as an 8-year concession to Smart Transit Operations.",
             "Private capital for fleet renewal; government keeps network planning.", ["TRN-PT"], 650,
             outcomes=[("Bus punctuality", "90%", "84%", "partial"), ("Public subsidy", "-20%", "-26%", "achieved")])
    decision("تفعيل مركز العمليات الموحد", "administrative", "Incidents tracked separately by each ministry.",
             "Create a single local operations center with shared incident management.", "Faster coordinated response.",
             ["GOV"], 90, review_in=60)
    decision("مقترح: توحيد الإدارات المساندة في الوزارات", "structural", "Each ministry runs its own admin and HR support.",
             "Proposal to centralise HR and finance support functions in the Administrative Affairs Agency.",
             "Reduce duplicated support roles.", ["ADM"], 5, status="proposed", proposed="orgdev", approved="governor")

    for i, (text, ucode, due_off, status, prog) in enumerate([
        ("رفع نسبة الالتزام بمدة إصلاح الحفر إلى 80% خلال ربعين", "WRK-RD", -20, "in_progress", 45),
        ("تقديم خطة لمعالجة تراكم بلاغات النظافة في حي السلام", "MUN-CLN", -35, "open", 10),
        ("إعداد دراسة جدوى لتحويل إدارة النظافة إلى شركة", "PLN-ECO", 30, "in_progress", 30),
        ("نشر بيانات المشاريع المتأخرة للمجلس شهرياً", "PLN", 15, "in_progress", 60),
        ("إطلاق خدمة تتبع الطلبات عبر الجوال", "ADM-DGT", -5, "done", 100),
        ("مراجعة عقود الصيانة المنتهية خلال 90 يوماً", "FIN-BDG", 45, "open", 0),
    ]):
        x = Directive(ref=f"DIR-{YEAR}-{i + 1:04d}", text=text, issued_by=users["governor"].id,
                      issued_at=now - timedelta(days=60 - i * 5), unit_id=units[ucode].id,
                      due_date=date.today() + timedelta(days=due_off), status=status, progress=prog,
                      completed_at=now - timedelta(days=8) if status == "done" else None,
                      progress_notes=[{"at": (now - timedelta(days=10)).isoformat(), "by": "demo", "note": "تحديث دوري",
                                       "progress": prog}] if prog else [])
        db.add(x)
    for title, body, ucode in [
        ("الدمج الهيكلي دون توحيد الإجراءات لا يحسن الخدمة", "Merging two roads sections did not improve repair times "
         "because dispatch rules were not unified first. Unify processes and systems before or with the merge.", "WRK-RD"),
        ("عقود الأداء تنجح عند ربط الغرامات بمؤشر واحد واضح", "The lighting contract worked because penalties were tied to "
         "a single measurable indicator (48-hour repair).", "WRK-LGT"),
        ("رفع الرسوم يقلل الطلبات في الأحياء محدودة الدخل", "The permit-fee increase reduced applications mostly in lower-income "
         "districts; consider tiered fees.", "WRK-BLD"),
    ]:
        db.add(Lesson(title=title, body=body, entity_type="org_unit", entity_id=units[ucode].id, tags=["demo"],
                      author_id=users["planner"].id))
    audit.record(db, actor=None, action="system.seed_demo", summary="Demo data loaded (fictional government)")
    db.commit()

    # ---------------- one real restructuring through the engine (creates genuine history)
    plan = RestructuringPlan(ref=f"RP-{YEAR}-0001", title="فصل الهندسة المرورية عن النقل العام وإلحاقها بديوان المحافظ مؤقتاً / "
                             "Detach Traffic Engineering to report to the Governor's office (pilot)",
                             justification="Pilot: faster decisions on junction safety while the transport ministry is reviewed.",
                             effective_year=YEAR, created_by=users["orgdev"].id, status="approved",
                             approved_by=users["governor"].id, approved_at=now - timedelta(days=30),
                             operations=[RestructuringOperation(seq=1, op_type="detach_to_head",
                                                                params={"unit_id": units["TRN-TRF"].id})])
    db.add(plan)
    db.flush()
    report = engine.execute(db, plan, users["orgdev"].id)
    plan.status, plan.executed_by, plan.executed_at, plan.result = "executed", users["orgdev"].id, now - timedelta(days=28), report
    audit.record(db, actor=users["orgdev"], action="restructuring.execute", entity_type="restructuring_plan",
                 entity_id=plan.id, summary=f"Plan {plan.ref} executed (demo)", approved_by=users["governor"].id)
    db.commit()
    from app.seed.phase2 import seed_phase2
    extra = seed_phase2(db, DEMO_PASSWORD)
    all_users = [u.username for u in db.scalars(select(User).order_by(User.id))]
    return {"users": all_users, "password": DEMO_PASSWORD, "units": len(units),
            "requests": ref_n, "districts": len(districts), **extra}
