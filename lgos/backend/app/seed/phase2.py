"""Demo data for the phase-2 modules (same fictional government; everything here is invented).

Called at the end of seed-demo. Creates roles/users for the new modules, workflows and cases, citizen accounts,
HR operations, procurement and contracts, company operations, oversight, public safety, courts and regulations.
"""

from __future__ import annotations

import hashlib
import random
import secrets
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.analytics.models import AiSuggestion
from app.companies.models import BoardMember, Company, OwnershipEvent
from app.core.models import ModuleState, Role, RoleAssignment, RolePermission, User
from app.core.registry import MODULES
from app.core.security import hash_password
from app.finance.models import BudgetLine
from app.hr.models import Applicant, AttendanceRecord, Employee, Evaluation, LeaveRequest, PayrollLine, PayrollRun, Position, Vacancy
from app.judiciary.models import CourtCase, Hearing, Judgment, Regulation
from app.ops.models import District, ServiceRequest, ServiceType, Violation
from app.org.models import OrgUnit
from app.oversight.models import AuditFinding, FindingResponse, IntegrityReport, InterestDeclaration
from app.police.models import PatrolShift, SafetyReport
from app.portal.models import Appointment, AppointmentSlot, Citizen, Payment
from app.procurement.models import Asset, Bid, Commitment, Contract, ContractPayment, PurchaseRequest, Tender, Vendor
from app.reports.models import ReportSchedule
from app.workflow import engine as wf
from app.workflow.models import CaseAttachment, CaseEvent, WorkflowDefinition

DEMO_TRACKING_CODE = "DEMO-TRACK-2026"
KEYWORDS = {
    "waste_collection": ["نفايات", "حاوية", "قمامة", "garbage", "bin", "waste", "trash"],
    "street_cleaning": ["نظافة", "اتساخ", "كنس", "dirty", "sweep", "cleaning"],
    "illegal_dumping": ["رمي", "مخلفات", "أنقاض", "dumping", "debris", "rubble"],
    "pothole": ["حفرة", "حفر", "هبوط", "أسفلت", "pothole", "asphalt", "road damage"],
    "street_light": ["إنارة", "عمود", "مظلم", "لمبة", "light", "lamp", "dark"],
    "building_permit": ["رخصة بناء", "بناء", "permit", "construction"],
    "park_maintenance": ["حديقة", "ألعاب", "عشب", "park", "playground"],
    "shop_inspection": ["مطعم", "محل", "تسمم", "صحية", "restaurant", "shop", "food"],
    "traffic_signal": ["إشارة", "مرور", "signal", "traffic light"],
    "bus_service": ["حافلة", "باص", "محطة", "bus", "stop"],
}


def _perm(db: Session, role_key: str, perms: set[str]) -> None:
    r = db.scalar(select(Role).where(Role.key == role_key))
    have = set(r.permission_keys)
    for k in sorted(perms - have):
        r.permissions.append(RolePermission(permission_key=k))


def seed_phase2(db: Session, password: str) -> dict:
    rng = random.Random(4242)
    now = datetime.now(UTC)
    today = date.today()
    year = today.year
    units = {u.code: u for u in db.scalars(select(OrgUnit))}
    users = {u.username: u for u in db.scalars(select(User))}
    districts = list(db.scalars(select(District).order_by(District.code)))
    types = {t.key: t for t in db.scalars(select(ServiceType))}

    # ---------------- modules: the demo shows everything, including optional ones
    for st in db.scalars(select(ModuleState)):
        st.enabled = True
    for k in MODULES:
        if not db.get(ModuleState, k):
            db.add(ModuleState(key=k, enabled=True))
    for key, words in KEYWORDS.items():
        if key in types:
            types[key].keywords = words
            types[key].public = True

    # ---------------- roles & users
    _perm(db, "governor", {"judiciary.stats", "police.read", "companies.ownership.approve", "reports.use", "reports.schedule",
                           "analytics.use", "oversight.respond", "integrity.declare", "workflow.read", "procurement.read"})
    _perm(db, "deputy_governor", {"reports.use", "workflow.read", "legislation.draft", "integrity.declare", "oversight.respond"})
    _perm(db, "minister", {"workflow.read", "workflow.process", "procurement.read", "procurement.request", "hr.manage", "hr.read",
                           "oversight.respond", "integrity.declare", "reports.use", "analytics.use", "assets.manage"})
    _perm(db, "finance_minister", {"procurement.read", "procurement.approve", "procurement.award", "contracts.manage",
                                   "hr.payroll.approve", "reports.use", "reports.schedule", "companies.ownership.propose",
                                   "integrity.declare", "portal.manage", "companies.manage"})
    _perm(db, "auditor", {"oversight.manage", "oversight.read", "reports.use", "procurement.read", "workflow.read"})
    _perm(db, "council_member", {"legislation.enact", "judiciary.stats", "reports.use", "oversight.read"})
    _perm(db, "planner", {"legislation.draft", "reports.use", "workflow.read", "workflow.process"})
    _perm(db, "ops_operator", {"workflow.read", "analytics.use", "services.manage"})
    _perm(db, "system_admin", {"workflow.design", "portal.manage", "reports.use"})
    _perm(db, "judge", {"judiciary.read", "judiciary.judge", "judiciary.stats"})
    new_roles = {
        "service_agent": ("موظف خدمة المراجعين", "Service agent", {"org.read", "workflow.read", "workflow.process", "services.read",
                          "services.manage", "portal.manage", "analytics.use"}, "executive"),
        "hr_officer": ("مسؤول الموارد البشرية", "HR officer", {"org.read", "hr.read", "hr.manage", "hr.recruit", "hr.payroll.prepare",
                       "hr.sensitive.read", "reports.use"}, "executive"),
        "procurement_officer": ("مسؤول المشتريات", "Procurement officer", {"org.read", "finance.read", "procurement.read",
                                "procurement.request", "contracts.manage", "assets.manage", "reports.use", "integrity.declare"}, "executive"),
        "police_officer": ("ضابط السلامة العامة", "Public-safety officer", {"org.read", "ops.read", "police.read", "police.manage"}, "executive"),
        "court_clerk": ("كاتب المحكمة", "Court clerk", {"org.read", "judiciary.read", "judiciary.manage", "judiciary.stats"}, "judicial"),
    }
    roles = {r.key: r for r in db.scalars(select(Role))}
    for key, (ar, en, ps, domain) in new_roles.items():
        r = Role(key=key, name_ar=ar, name_en=en, domain=domain, require_mfa=False,
                 permissions=[RolePermission(permission_key=k) for k in sorted(ps)])
        db.add(r)
        roles[key] = r
    db.flush()
    pw = hash_password(password)
    for uname, full, role, scope in [("agent", "منى العمري", "service_agent", "WRK"), ("engineer", "م. ياسر البقمي", "service_agent", "WRK-BLD"),
                                     ("inspector", "غادة الرويلي", "service_agent", "MUN-HLT"), ("hr", "بندر الغامدي", "hr_officer", None),
                                     ("buyer", "لمى الشهري", "procurement_officer", None),
                                     ("police", "العقيد ماجد السهلي", "police_officer", None), ("clerk", "عادل الجهني", "court_clerk", "COURT")]:
        u = User(username=uname, full_name=full, password_hash=pw, locale="ar",
                 home_unit_id=units[scope].id if scope else units["GOV"].id)
        db.add(u)
        db.flush()
        users[uname] = u
        db.add(RoleAssignment(user_id=u.id, role_id=roles[role].id, scope_unit_id=units[scope].id if scope else None,
                              valid_from=now - timedelta(days=300), reason="demo"))
    db.flush()

    # ---------------- workflows
    defs = {}
    spec = [
        ("building_permit", "رخصة بناء سكني أو تجاري", "Building permit (residential / commercial)", "permit", "WRK",
         [{"key": "plot_no", "label_ar": "رقم القطعة", "label_en": "Plot number", "type": "text", "required": True},
          {"key": "area_m2", "label_ar": "مساحة البناء (م²)", "label_en": "Built area (m²)", "type": "number", "required": True},
          {"key": "floors", "label_ar": "عدد الأدوار", "label_en": "Floors", "type": "number", "required": True},
          {"key": "usage", "label_ar": "الاستخدام", "label_en": "Use", "type": "select", "required": True,
           "options": ["residential", "commercial"]},
          {"key": "engineer_office", "label_ar": "المكتب الهندسي", "label_en": "Engineering office", "type": "text"}],
         [{"key": "intake", "name_ar": "استلام وتدقيق", "name_en": "Intake check", "unit_id": units["WRK-BLD"].id, "sla_days": 2,
           "actions": ["approve", "return", "reject"]},
          {"key": "engineering", "name_ar": "المراجعة الهندسية", "name_en": "Engineering review", "unit_id": units["WRK-BLD"].id,
           "sla_days": 5, "actions": ["approve", "return", "reject"], "distinct_actor": True, "required_attachments": ["site_plan"]},
          {"key": "planning", "name_ar": "مطابقة التخطيط العمراني", "name_en": "Urban-planning compliance", "unit_id": units["PLN-URB"].id,
           "sla_days": 5, "actions": ["approve", "return", "reject"], "when": {"field": "usage", "op": "eq", "value": "commercial"}},
          {"key": "final", "name_ar": "الاعتماد النهائي", "name_en": "Final approval", "unit_id": units["WRK"].id, "sla_days": 3,
           "actions": ["approve", "reject"], "distinct_actor": True}],
         [{"label_ar": "رسم أساسي", "label_en": "Base fee", "amount": "500"},
          {"label_ar": "رسم المساحة", "label_en": "Area fee", "amount": "2", "per_field": "area_m2"},
          {"label_ar": "رسم الأدوار الإضافية", "label_en": "Extra floors fee", "amount": "1000", "when": {"field": "floors", "op": "gt", "value": 3}}],
         [{"kind": "site_plan", "label_ar": "المخطط", "label_en": "Site plan"}, {"kind": "deed", "label_ar": "الصك", "label_en": "Title deed"}]),
        ("shop_license", "رخصة محل تجاري", "Shop licence", "license", "MUN",
         [{"key": "shop_name", "label_ar": "اسم المحل", "label_en": "Shop name", "type": "text", "required": True},
          {"key": "activity", "label_ar": "النشاط", "label_en": "Activity", "type": "select", "required": True,
           "options": ["food", "retail", "services"]},
          {"key": "area_m2", "label_ar": "المساحة (م²)", "label_en": "Area (m²)", "type": "number", "required": True}],
         [{"key": "review", "name_ar": "مراجعة الطلب", "name_en": "Application review", "unit_id": units["MUN-HLT"].id, "sla_days": 3,
           "actions": ["approve", "return", "reject"]},
          {"key": "inspection", "name_ar": "الكشف الصحي", "name_en": "Health inspection", "unit_id": units["MUN-HLT"].id, "sla_days": 5,
           "actions": ["approve", "reject"], "distinct_actor": True, "when": {"field": "activity", "op": "eq", "value": "food"}},
          {"key": "issue", "name_ar": "إصدار الرخصة", "name_en": "Issue licence", "unit_id": units["MUN"].id, "sla_days": 2,
           "actions": ["approve", "reject"]}],
         [{"label_ar": "رسم الرخصة", "label_en": "Licence fee", "amount": "300"},
          {"label_ar": "رسم المساحة", "label_en": "Area fee", "amount": "5", "per_field": "area_m2"}], []),
        ("road_event", "تصريح فعالية على الطريق العام", "Public-road event permit", "permit", "TRN",
         [{"key": "event_name", "label_ar": "اسم الفعالية", "label_en": "Event", "type": "text", "required": True},
          {"key": "date", "label_ar": "التاريخ", "label_en": "Date", "type": "date", "required": True},
          {"key": "expected_people", "label_ar": "عدد الحضور المتوقع", "label_en": "Expected attendance", "type": "number", "required": True}],
         [{"key": "traffic", "name_ar": "دراسة مرورية", "name_en": "Traffic review", "unit_id": units["TRN-TRF"].id, "sla_days": 3,
           "actions": ["approve", "return", "reject"]},
          {"key": "approval", "name_ar": "الموافقة", "name_en": "Approval", "unit_id": units["TRN"].id, "sla_days": 2,
           "actions": ["approve", "reject"]}],
         [], []),
    ]
    for key, ar, en, cat, owner, form, stages, fees, atts in spec:
        d = WorkflowDefinition(key=key, version=1, name_ar=ar, name_en=en, category=cat, owning_unit_id=units[owner].id,
                               form_schema=form, stages=stages, fee_rules=fees, required_attachments=atts, status="active",
                               created_by=users["admin"].id, published_by=users["admin"].id, published_at=now - timedelta(days=200))
        db.add(d)
        db.flush()
        problems = wf.validate_definition(db, d)
        assert not problems, (key, problems)
        defs[key] = d

    # ---------------- citizens
    cpw = hash_password(password)
    citizens = []
    for i, (name, email) in enumerate([("عبدالرحمن الحربي", "citizen1@demo.example"), ("سارة القحطاني", "citizen2@demo.example"),
                                       ("Omar Haddad", "citizen3@demo.example")]):
        c = Citizen(email=email, full_name=name, phone=f"05000000{i + 1}", password_hash=cpw, is_demo=True)
        db.add(c)
        citizens.append(c)
    db.flush()

    # ---------------- cases (built through the engine so events and fees are real)
    def point(d: District) -> tuple[float, float]:
        lat, lng = db.execute(select(func.ST_Y(func.ST_Centroid(District.geom)), func.ST_X(func.ST_Centroid(District.geom)))
                              .where(District.id == d.id)).one()
        return lat + rng.uniform(-0.01, 0.01), lng + rng.uniform(-0.01, 0.01)

    centroids = {d.id: point(d) for d in districts}

    class Actor:  # minimal principal for seeding through the engine
        def __init__(self, u: User):
            self.user, self.id, self.full_name, self.ip = u, u.id, u.full_name, None

        def can(self, *_a, **_k):
            return True

    actors = {k: Actor(users[u]) for k, u in {"intake": "agent", "engineering": "engineer", "planning": "planner", "final": "works",
                                               "review": "municipal", "inspection": "inspector", "issue": "municipal",
                                               "traffic": "transport", "approval": "transport"}.items()}
    agent = actors["intake"]
    names = ["فيصل", "نوال", "تركي", "هيفاء", "ماجد", "أمل", "سلمان", "لطيفة", "Ahmed", "Lina"]
    cases = []
    for i in range(64):
        key = rng.choices(["building_permit", "shop_license", "road_event"], weights=[5, 4, 1])[0]
        d = rng.choice(districts)
        lat, lng = centroids[d.id]
        if key == "building_permit":
            form = {"plot_no": f"{rng.randint(100, 999)}/{rng.randint(1, 40)}", "area_m2": rng.choice([250, 320, 400, 600, 900]),
                    "floors": rng.choice([2, 2, 3, 4]), "usage": rng.choice(["residential", "residential", "commercial"])}
        elif key == "shop_license":
            form = {"shop_name": f"محل {rng.choice(names)}", "activity": rng.choice(["food", "retail", "services"]),
                    "area_m2": rng.choice([40, 60, 90, 120])}
        else:
            form = {"event_name": "سباق خيري", "date": (today + timedelta(days=20)).isoformat(), "expected_people": 400}
        cit = citizens[0] if i in (0, 1, 2) else citizens[1] if i in (3, 4) else None
        k = wf.open_case(db, defs[key], applicant_name=cit.full_name if cit else f"{rng.choice(names)} {rng.choice(['الشمري', 'المالكي', 'الدوسري'])}",
                         applicant_contact=cit.email if cit else None, form_data=form, channel="portal" if cit or rng.random() < 0.45 else "counter",
                         citizen_id=cit.id if cit else None, district_id=d.id, lat=lat, lng=lng)
        age = rng.uniform(1, 75)
        k.submitted_at = now - timedelta(days=age)
        cases.append((k, age))
    db.flush()
    for k, age in cases:
        steps = rng.choices([0, 1, 2, 3, 9], weights=[3, 3, 2, 2, 4])[0]
        for _ in range(steps):
            if k.status not in ("submitted", "in_review"):
                break
            stage = wf.stage_def(k)
            actor = actors[stage["key"]]
            for att in stage.get("required_attachments") or []:
                db.add(CaseAttachment(case_id=k.id, kind=att, filename=f"{att}.pdf", content_type="application/pdf", size=180_000,
                                      sha256=hashlib.sha256(f"{k.id}{att}".encode()).hexdigest(), storage_key=f"demo/{k.id}-{att}",
                                      uploaded_by_user_id=agent.id))
                db.flush()
            r = rng.random()
            if r < 0.07 and "reject" in stage["actions"]:
                wf.act(db, k, actor, "reject", "الطلب غير مطابق لاشتراطات البناء في المنطقة")
            elif r < 0.15 and "return" in stage["actions"]:
                wf.act(db, k, actor, "return", "يرجى إرفاق مخطط معتمد من مكتب هندسي")
            else:
                nxt = k.snapshot["route"].index(k.stage_key) + 1 >= len(k.snapshot["route"])
                if nxt and k.fees_total > k.fees_paid:
                    db.add(Payment(ref=f"PAY-{secrets.token_hex(5).upper()}", citizen_id=k.applicant_citizen_id, case_id=k.id,
                                   amount=k.fees_total - k.fees_paid, provider="simulated" if k.channel == "portal" else "counter",
                                   status="paid", receipt_no=f"R-{secrets.token_hex(4).upper()}", paid_at=now - timedelta(days=age / 2)))
                    k.fees_paid = k.fees_total
                wf.act(db, k, actor, "approve", None)
        # spread the history over the case's real age and let some open cases run late
        evs = list(db.scalars(select(CaseEvent).where(CaseEvent.case_id == k.id).order_by(CaseEvent.id)))
        for j, e in enumerate(evs):
            e.at = k.submitted_at + timedelta(days=age * j / max(1, len(evs)))
        if k.status in ("approved", "rejected"):
            k.closed_at = evs[-1].at
        elif k.status in ("submitted", "in_review"):
            sla = int(wf.stage_def(k)["sla_days"])
            k.stage_started_at = evs[-1].at
            k.stage_due_at = k.stage_started_at + timedelta(days=sla)
    db.flush()
    escalated = wf.escalate_overdue(db)

    # ---------------- portal requests, violations, appointments
    c1 = citizens[0]
    for txt, tkey, st, days in [("حاوية النفايات ممتلئة منذ ثلاثة أيام أمام المسجد", "waste_collection", "closed", 20),
                                ("حفرة كبيرة في الشارع الرئيسي قرب المدرسة", "pothole", "in_progress", 6),
                                ("عمود الإنارة مطفأ في نهاية الشارع", "street_light", "open", 1)]:
        t = types[tkey]
        d = districts[1]
        lat, lng = centroids[d.id]
        db.add(ServiceRequest(ref=f"SR-P-{secrets.token_hex(3).upper()}", type_id=t.id, kind="request", status=st, unit_id=t.owning_unit_id,
                              district_id=d.id, description=txt, due_at=now - timedelta(days=days) + timedelta(days=t.sla_days),
                              closed_at=now - timedelta(days=days - 2) if st == "closed" else None, channel="portal", citizen_id=c1.id,
                              satisfaction=4 if st == "closed" else None, created_at=now - timedelta(days=days),
                              geom=f"SRID=4326;POINT({lng} {lat})"))
    n = 0
    for v in db.scalars(select(Violation).order_by(Violation.id)):
        n += 1
        v.ref = f"VIO-{year % 100}-{n:05d}"
        if v.fine_amount is None and v.kind in ("building", "encroachment", "illegal_dumping"):
            v.fine_amount = Decimal(rng.choice([500, 1000, 2500, 5000]))
    db.flush()
    vio = list(db.scalars(select(Violation).where(Violation.fine_amount.is_not(None), Violation.status.in_(("open", "confirmed")))
                          .order_by(Violation.id).limit(4)))
    for v, cit in zip(vio, [c1, c1, citizens[1], citizens[2]], strict=False):
        v.violator_citizen_id = cit.id
        v.description = "مخالفة رصدت أثناء الجولة الرقابية" if v.kind != "illegal_dumping" else "رمي مخلفات بناء في أرض فضاء"
    for unit_code, label_ar, label_en in (("WRK-BLD", "مراجعة رخص البناء", "Building permits desk"),
                                          ("MUN-HLT", "استشارات الرخص الصحية", "Health licensing advice")):
        for dd in range(1, 11):
            day = today + timedelta(days=dd)
            if day.weekday() in (4, 5):
                continue
            for h in (9, 10, 11, 12):
                st = datetime(day.year, day.month, day.day, h - 3, 0, tzinfo=UTC)  # 09:00 local (UTC+3)
                db.add(AppointmentSlot(unit_id=units[unit_code].id, label_ar=label_ar, label_en=label_en, starts_at=st,
                                       ends_at=st + timedelta(minutes=30), capacity=2))
    db.flush()
    slot = db.scalar(select(AppointmentSlot).order_by(AppointmentSlot.starts_at).limit(1))
    slot.booked = 1
    db.add(Appointment(ref="APT-DEMO01", slot_id=slot.id, citizen_id=c1.id, purpose="استفسار عن اشتراطات رخصة البناء"))

    # ---------------- HR operations
    emps = list(db.scalars(select(Employee).where(Employee.status == "active")))
    rows = []
    workdays = [today - timedelta(days=i) for i in range(1, 29) if (today - timedelta(days=i)).weekday() not in (4, 5)]
    unit_absence = {u.id: rng.uniform(0.01, 0.06) for u in units.values()}
    for e in emps:
        for dday in workdays:
            r = rng.random()
            a = unit_absence[e.unit_id]
            st = "absent" if r < a else "late" if r < a + 0.08 else "remote" if r < a + 0.11 else "present"
            rows.append({"employee_id": e.id, "unit_id": e.unit_id, "day": dday, "status": st,
                         "minutes_late": rng.randint(5, 50) if st == "late" else 0})
    db.execute(insert(AttendanceRecord), rows)
    hr_user = users["hr"]
    for e in rng.sample(emps, 26):
        start = today + timedelta(days=rng.randint(-40, 30))
        days = rng.choice([3, 5, 7, 10])
        st = "approved" if start < today else rng.choice(["pending", "pending", "approved"])
        db.add(LeaveRequest(employee_id=e.id, unit_id=e.unit_id, leave_type=rng.choice(["annual", "annual", "sick", "emergency"]),
                            start_date=start, end_date=start + timedelta(days=days - 1), days=days, status=st,
                            requested_by=hr_user.id, decided_by=users["works"].id if st == "approved" else None,
                            decided_at=now - timedelta(days=2) if st == "approved" else None))
    for e in emps:
        score = Decimal(str(round(min(5, max(1.5, rng.gauss(3.6, 0.6))), 2)))
        db.add(Evaluation(employee_id=e.id, unit_id=e.unit_id, period=str(year - 1), score=score, status="final",
                          evaluator_id=hr_user.id))
    for code in ("WRK-BLD", "MUN-HLT", "ADM-DGT", "TRN-TRF"):
        pos = Position(unit_id=units[code].id, title_ar="أخصائي", title_en="Specialist", grade="L3", status="vacant")
        db.add(pos)
        db.flush()
        if code in ("WRK-BLD", "ADM-DGT"):
            v = Vacancy(ref=f"VAC-{year}-{pos.id:03d}", position_id=pos.id, unit_id=pos.unit_id, title_ar=pos.title_ar,
                        title_en=pos.title_en, requirements="Bachelor's degree; 3+ years experience", salary_offer=Decimal(12500),
                        closes_on=today + timedelta(days=14), created_by=hr_user.id)
            db.add(v)
            db.flush()
            for nm in ("مها الحربي", "خالد الشهري", "ريان القرني"):
                db.add(Applicant(vacancy_id=v.id, full_name=nm, stage=rng.choice(["applied", "screening", "interview"]),
                                 score=Decimal(rng.randint(55, 92))))
    prev = (today.replace(day=1) - timedelta(days=1))
    run = PayrollRun(period=f"{prev:%Y-%m}", status="posted", prepared_by=hr_user.id, approved_by=users["finance"].id,
                     posted_at=now - timedelta(days=today.day), rules={"housing_pct": 25, "transport_fixed": 500, "social_insurance_pct": 9.75})
    db.add(run)
    db.flush()
    tg = td = Decimal(0)
    plines = []
    for e in emps:
        if e.employer_company_id:
            continue
        hous = (e.monthly_salary * Decimal("0.25")).quantize(Decimal("0.01"))
        ins = (e.monthly_salary * Decimal("0.0975")).quantize(Decimal("0.01"))
        gross = e.monthly_salary + hous + 500
        plines.append({"run_id": run.id, "employee_id": e.id, "unit_id": e.unit_id, "basic": e.monthly_salary, "allowances": hous + 500,
                       "deductions": ins, "net": gross - ins, "detail": {"housing": str(hous), "transport": "500", "social_insurance": str(ins)}})
        tg += gross
        td += ins
    db.execute(insert(PayrollLine), plines)
    run.total_gross, run.total_deductions, run.total_net, run.employees = tg, td, tg - td, len(plines)

    # ---------------- vendors, procurement, contracts, assets
    comps = {c.name_en: c for c in db.scalars(select(Company))}
    vendors = []
    for i, (ar, en, cat, company) in enumerate([
        ("شركة البناء الحديث للمقاولات", "Modern Building Contracting", "construction", "Modern Building Contracting"),
        ("مؤسسة الطرق المتحدة", "United Roads Est.", "construction", None), ("شركة الإنارة الذكية", "Smart Lighting Co.", "electrical", None),
        ("شركة النظافة المتكاملة", "Integrated Cleaning Co.", "services", None), ("مكتب الرؤية الهندسية", "Vision Engineering Office", "consulting", None),
        ("شركة حلول البيانات", "Data Solutions Ltd.", "it", None), ("مؤسسة الحدائق الخضراء", "Green Gardens Est.", "landscaping", None),
        ("شركة المعدات الثقيلة", "Heavy Equipment Co.", "equipment", None), ("مصنع الإشارات المرورية", "Traffic Signs Factory", "manufacturing", None),
        ("شركة الوادي للأمن", "Valley Security Co.", "services", None)]):
        v = Vendor(name_ar=ar, name_en=en, registration_no=f"CR-{70100 + i}", category=cat,
                   company_id=comps[company].id if company else None, rating=Decimal(str(round(rng.uniform(3.1, 4.7), 2))),
                   status="suspended" if i == 9 else "active")
        db.add(v)
        vendors.append(v)
    db.flush()

    def line(code: str, cat: str) -> BudgetLine | None:
        return db.scalar(select(BudgetLine).where(BudgetLine.unit_id == units[code].id, BudgetLine.year == year,
                                                  BudgetLine.category == cat, BudgetLine.status == "active"))

    def commit_amount(bl: BudgetLine, stype: str, sid: int, amount: Decimal, open_amount: Decimal) -> None:
        db.add(Commitment(budget_line_id=bl.id, source_type=stype, source_id=sid, amount=amount, open_amount=open_amount,
                          status="open" if open_amount > 0 else "consumed"))
        bl.committed += open_amount

    pr_n = tnd_n = cnt_n = 0
    contract_specs = [
        ("صيانة الطرق الرئيسية - المرحلة الثانية", "WRK-RD", "maintenance", 0, Decimal(4_800_000), -300, 420, 0.62),
        ("عقد صيانة الإنارة بالأداء", "WRK-LGT", "maintenance", 2, Decimal(2_100_000), -500, 230, 0.78),
        ("جمع ونقل النفايات - القطاع الشمالي", "MUN-WST", "maintenance", 3, Decimal(6_900_000), -380, 40, 0.88),
        ("تنسيق وصيانة الحدائق العامة", "MUN-PRK", "maintenance", 6, Decimal(1_350_000), -200, 165, 0.51),
        ("إشراف هندسي على مشروع تصريف الأمطار", "WRK-RD", "capital", 4, Decimal(950_000), -150, 210, 0.40),
        ("منصة الخدمات الرقمية - التطوير والتشغيل", "ADM-DGT", "programs", 5, Decimal(1_800_000), -90, 275, 0.30),
        ("توريد وتركيب لوحات إرشادية", "TRN-TRF", "maintenance", 8, Decimal(640_000), -60, 25, 0.70),
        ("استئجار معدات ثقيلة للطوارئ", "WRK-RD", "operations", 7, Decimal(720_000), -400, -10, 1.0),
    ]
    contracts = []
    for title, code, cat, vi, value, start_off, end_off, paid_share in contract_specs:
        bl = line(code, cat) or line(code, "operations")
        room = bl.allocated - bl.transferred_out - bl.spent - bl.committed
        value = min(value, (room * Decimal("0.45")).quantize(Decimal("1000")))
        pr_n += 1
        pr = PurchaseRequest(ref=f"PR-{year}-{pr_n:04d}", unit_id=units[code].id, budget_line_id=bl.id, title=title,
                             estimated_amount=value * Decimal("1.05"), status="awarded", requested_by=users["buyer"].id,
                             approved_by=users["finance"].id, decided_at=now + timedelta(days=start_off - 40))
        db.add(pr)
        db.flush()
        commit_amount(bl, "purchase_request", pr.id, pr.estimated_amount, Decimal(0))
        tnd_n += 1
        t = Tender(ref=f"TND-{year}-{tnd_n:04d}", purchase_request_id=pr.id, status="awarded", closes_at=now + timedelta(days=start_off - 10),
                   awarded_by=users["finance"].id)
        db.add(t)
        db.flush()
        win = None
        for vv in (rng.sample([v for v in vendors[:9] if v is not vendors[vi]], 2) + [vendors[vi]]):
            b = Bid(tender_id=t.id, vendor_id=vv.id, amount=value if vv is vendors[vi] else value * Decimal(str(rng.uniform(1.03, 1.2))).quantize(Decimal("0.01")),
                    technical_score=Decimal(rng.randint(70, 92)), status="won" if vv is vendors[vi] else "lost")
            db.add(b)
            db.flush()
            if vv is vendors[vi]:
                win = b
        t.awarded_bid_id = win.id
        cnt_n += 1
        c = Contract(ref=f"CNT-{year}-{cnt_n:04d}", title=title, vendor_id=vendors[vi].id, unit_id=units[code].id, budget_line_id=bl.id,
                     tender_id=t.id, value=value, start_date=today + timedelta(days=start_off), end_date=today + timedelta(days=end_off),
                     status="active" if end_off > 0 else "completed", performance=Decimal("4.20") if end_off <= 0 else None)
        db.add(c)
        db.flush()
        paid = (value * Decimal(str(paid_share))).quantize(Decimal("0.01"))
        c.paid = paid
        for q in range(3):
            db.add(ContractPayment(contract_id=c.id, amount=(paid / 3).quantize(Decimal("0.01")), invoice_ref=f"INV-{c.id}-{q + 1}",
                                   paid_on=today + timedelta(days=start_off + 30 * (q + 1)), recorded_by=users["buyer"].id))
        commit_amount(bl, "contract", c.id, value, value - paid if c.status == "active" else Decimal(0))
        contracts.append(c)
    for title, code, cat, amount, st in [("أجهزة حاسب لمركز الخدمات", "ADM-DGT", "operations", Decimal(180_000), "submitted"),
                                         ("سيارات تفتيش صحي (3)", "MUN-HLT", "operations", Decimal(240_000), "submitted"),
                                         ("صيانة إشارات مرورية ذكية", "TRN-TRF", "maintenance", Decimal(290_000), "approved"),
                                         ("حاويات نفايات جديدة", "MUN-WST", "maintenance", Decimal(450_000), "tendering")]:
        bl = line(code, cat) or line(code, "operations")
        pr_n += 1
        pr = PurchaseRequest(ref=f"PR-{year}-{pr_n:04d}", unit_id=units[code].id, budget_line_id=bl.id, title=title, estimated_amount=amount,
                             status=st, requested_by=users["buyer"].id, approved_by=users["finance"].id if st != "submitted" else None,
                             decided_at=now - timedelta(days=6) if st != "submitted" else None)
        db.add(pr)
        db.flush()
        if st in ("approved", "tendering"):
            commit_amount(bl, "purchase_request", pr.id, amount, amount)
        if st == "tendering":
            tnd_n += 1
            t = Tender(ref=f"TND-{year}-{tnd_n:04d}", purchase_request_id=pr.id, status="evaluation", closes_at=now - timedelta(days=1))
            db.add(t)
            db.flush()
            for vv, mult, tech in ((vendors[3], "0.97", 78), (vendors[0], "0.92", 71), (vendors[7], "1.04", 88)):
                db.add(Bid(tender_id=t.id, vendor_id=vv.id, amount=(amount * Decimal(mult)).quantize(Decimal("0.01")), technical_score=Decimal(tech)))
    db.add(InterestDeclaration(user_id=users["finance"].id, vendor_id=vendors[0].id, nature="family",
                               details="Brother-in-law is a partner (demo declaration)", declared_on=today - timedelta(days=120)))
    db.add(InterestDeclaration(user_id=users["planner"].id, vendor_id=vendors[0].id, nature="employment",
                               details="Spouse works at the vendor (demo)", declared_on=today - timedelta(days=200)))
    asset_n = 0
    for cat, ar, en, code, cost, life, n_ in [("vehicle", "شاحنة نفايات", "Garbage truck", "MUN-WST", 650_000, 8, 12),
                                              ("vehicle", "سيارة تفتيش", "Inspection car", "MUN-HLT", 110_000, 5, 6),
                                              ("equipment", "معدة رصف", "Paving machine", "WRK-RD", 1_900_000, 12, 3),
                                              ("building", "مبنى إداري", "Office building", "GOV", 28_000_000, 40, 1),
                                              ("it", "خوادم مركز البيانات", "Data-centre servers", "ADM-DGT", 2_400_000, 5, 2),
                                              ("infrastructure", "شبكة إشارات ذكية", "Smart signal network", "TRN-TRF", 7_500_000, 15, 1),
                                              ("land", "أرض مخصصة لمرفق عام", "Land reserved for public facility", "PLN-URB", 15_000_000, 0, 2)]:
        for k in range(n_):
            asset_n += 1
            db.add(Asset(code=f"AST-{asset_n:04d}", name_ar=f"{ar} {k + 1}", name_en=f"{en} {k + 1}", category=cat, unit_id=units[code].id,
                         acquired_on=date(rng.randint(2016, year - 1), rng.randint(1, 12), 1), cost=Decimal(cost), useful_life_years=life,
                         status="maintenance" if rng.random() < 0.1 else "in_service", is_critical=cat in ("infrastructure", "it")))

    # ---------------- companies: boards and a pending privatization
    for cname, members in [("Valley Water Company", [("أ. حمد السالم", None, "chair"), ("د. منيرة الفهد", None, "independent")]),
                           ("Valley Development Co.", [("هند الزهراني", users["planner"].id, "member"), ("م. عمر الخطيب", None, "chair")])]:
        for full, uid, role in members:
            db.add(BoardMember(company_id=comps[cname].id, full_name=full, user_id=uid, role=role, since=date(year - 2, 1, 1)))
    vd = comps["Valley Development Co."]
    db.add(OwnershipEvent(ref=f"OWN-{year}-DEMO", company_id=vd.id, kind="privatization", share_before=vd.ownership_pct,
                          share_after=Decimal(35), proceeds=Decimal(32_000_000), counterparty="صندوق استثمار خاص (وهمي)",
                          rationale="Reduce the government's stake to attract private capital for the riverside project while keeping "
                                    "a blocking minority.", proposed_by=users["finance"].id))

    # ---------------- oversight
    f_n = 0
    for subj, title, sev, st, due in [("WRK-RD", "تجزئة عقود صيانة لتفادي المنافسة العامة", 4, "open", 20),
                                      ("MUN-WST", "ضعف التحقق من كميات النفايات المفوترة", 3, "responded", 35),
                                      ("ADM-HR", "تأخر تحديث سجلات الحضور الإلكتروني", 2, "implementing", -5),
                                      ("FIN-REV", "رسوم غير محصلة على رخص منتهية", 3, "open", -12),
                                      ("TRN-PT", "عدم تطبيق غرامات التأخير على مشغل النقل", 3, "closed", -60)]:
        f_n += 1
        f = AuditFinding(ref=f"AF-{year}-{f_n:03d}", oversight_unit_id=units["AUDIT"].id, subject_unit_id=units[subj].id, title=title,
                         description="Observed during the annual compliance audit (demo).",
                         recommendation="Apply the procurement regulation strictly and report monthly to the commission.",
                         severity=sev, status=st, due_date=today + timedelta(days=due), opened_by=users["auditor"].id,
                         closed_by=users["auditor"].id if st == "closed" else None, closed_at=now - timedelta(days=30) if st == "closed" else None)
        db.add(f)
        db.flush()
        if st in ("responded", "implementing", "closed"):
            db.add(FindingResponse(finding_id=f.id, author_id=users["municipal"].id, side="executive",
                                   text="We accept the finding and have started corrective actions.",
                                   action_plan="Monthly reconciliation of invoices with weighbridge records.", progress=40))
    db.add(IntegrityReport(ref=f"IR-{year}-0001", tracking_hash=hashlib.sha256(DEMO_TRACKING_CODE.encode()).hexdigest(),
                           category="conflict_of_interest", subject_unit_id=units["WRK-BLD"].id,
                           description="An employee appears to process permits for a relative's engineering office (demo report).",
                           status="assessing", public_note="Your report is being assessed by the commission.", handler_unit_id=units["AUDIT"].id))
    db.add(IntegrityReport(ref=f"IR-{year}-0002", tracking_hash=hashlib.sha256(secrets.token_bytes(16)).hexdigest(), category="misuse_of_funds",
                           description="Fuel cards used on weekends for non-official trips (demo report).", status="investigating",
                           handler_unit_id=units["AUDIT"].id))

    # ---------------- public safety (aggregate)
    from app.police.api import snap
    cats = ["traffic_accident", "theft", "vandalism", "public_order", "noise", "unsafe_area"]
    weights_by_d = [1.0, 1.4, 0.7, 1.6, 1.0, 0.8, 1.1, 1.9, 0.6]
    srows = []
    for _ in range(520):
        d = rng.choices(districts, weights=weights_by_d[:len(districts)])[0]
        lat, lng = centroids[d.id]
        lat, lng = snap(lat + rng.gauss(0, 0.0028)), snap(lng + rng.gauss(0, 0.0028))
        cat = rng.choices(cats, weights=[6, 3, 2, 2, 2, 1])[0]
        hour = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 1, 2, 4, 5, 3, 2, 2, 3, 3, 3, 4, 5, 6, 6, 5, 4, 3, 2, 1])[0]
        at = (now - timedelta(days=rng.uniform(0, 180))).replace(hour=hour)
        srows.append({"category": cat, "severity": rng.choices([1, 2, 3], weights=[6, 3, 1])[0], "district_id": d.id, "occurred_at": at,
                      "source": "traffic" if cat == "traffic_accident" else "police", "status": "closed", "recorded_at": at,
                      "geom": f"SRID=4326;POINT({lng} {lat})"})
    db.execute(insert(SafetyReport), srows)
    for d in districts:
        for i in range(0, 90, 1):
            day = today - timedelta(days=i)
            for shift in ("morning", "evening", "night"):
                if rng.random() < 0.8:
                    db.add(PatrolShift(district_id=d.id, day=day, shift=shift, units=rng.randint(1, 3), hours=8))

    # ---------------- courts and regulations
    court = units["COURT"]
    judge = users["judge"]
    appealed = db.scalar(select(Violation).where(Violation.violator_citizen_id == citizens[1].id).limit(1))
    c_n = 0
    for kind, title, st, filed_days, outcome in [
        ("municipal_violation_appeal", f"Appeal against violation {appealed.ref if appealed else ''}", "filed", 9, None),
        ("administrative", "طعن في قرار رفض رخصة بناء", "scheduled", 40, None),
        ("administrative", "طعن في قرار إغلاق محل", "judgment", 120, "cancelled"),
        ("civil", "مطالبة تعويض عن ضرر مركبة بسبب حفرة", "judgment", 200, "for_claimant"),
        ("commercial", "نزاع على تنفيذ عقد صيانة", "in_session", 75, None),
        ("labor", "مطالبة مستحقات موظف سابق", "judgment", 160, "dismissed"),
        ("municipal_violation_appeal", "اعتراض على مخالفة تعدٍّ على الرصيف", "judgment", 90, "modified"),
    ]:
        c_n += 1
        resp = {"administrative": "WRK-BLD", "civil": "WRK-RD", "commercial": "WRK-LGT", "municipal_violation_appeal": "MUN-CLN"}.get(kind)
        cc = CourtCase(ref=f"CRT-{year}-{c_n:04d}", court_unit_id=court.id, kind=kind, title=title, status=st,
                       parties=[{"role": "claimant", "name": "مدعٍ (بيانات وهمية)"}, {"role": "respondent", "name": "جهة حكومية"}],
                       filed_at=now - timedelta(days=filed_days), judge_user_id=judge.id if st != "filed" else None,
                       respondent_unit_id=units[resp].id if resp else None,
                       violation_id=appealed.id if (kind == "municipal_violation_appeal" and st == "filed" and appealed) else None,
                       closed_at=now - timedelta(days=filed_days - 60) if st == "judgment" else None)
        db.add(cc)
        db.flush()
        if cc.violation_id:
            appealed.appeal_status = "pending"
        if st in ("scheduled", "in_session", "judgment"):
            db.add(Hearing(case_id=cc.id, at=now - timedelta(days=filed_days - 20), room="قاعة 2", outcome="Pleadings heard" if st != "scheduled" else None))
        if st == "scheduled":
            db.add(Hearing(case_id=cc.id, at=now + timedelta(days=6), room="قاعة 1"))
        if outcome:
            text = "حكمت المحكمة بما هو مبين في منطوق الحكم (نص تجريبي)."
            db.add(Judgment(case_id=cc.id, judge_user_id=judge.id, outcome=outcome, summary=f"Outcome: {outcome} (demo)", text=text,
                            issued_at=now - timedelta(days=filed_days - 60),
                            sha256=hashlib.sha256(f"{cc.ref}{outcome}{text}".encode()).hexdigest()))
    for i, (ar, en, st) in enumerate([("لائحة النظافة العامة والمخلفات", "Public cleanliness and waste by-law", "enacted"),
                                      ("لائحة اللوحات الإعلانية", "Signage and billboards by-law", "enacted"),
                                      ("لائحة إشغال الأرصفة", "Sidewalk occupancy by-law", "enacted"),
                                      ("لائحة الرسوم البلدية المتدرجة", "Tiered municipal fees by-law", "council_review"),
                                      ("لائحة الأنشطة على الطرق العامة", "Public-road activities by-law", "draft")]):
        db.add(Regulation(ref=f"REG-{year - (1 if st == 'enacted' else 0)}-{i + 1:03d}", title_ar=ar, title_en=en, status=st,
                          body=f"{ar}\n\nالمادة 1: تهدف هذه اللائحة إلى تنظيم ... (نص تجريبي)\nArticle 1: This by-law regulates ... (demo text)",
                          drafted_by=users["planner"].id, enacted_by=users["council"].id if st == "enacted" else None,
                          enacted_on=date(year - 1, 3 + i, 1) if st == "enacted" else None, tags=["demo"]))

    # ---------------- reports & AI suggestion history
    db.add(ReportSchedule(owner_id=users["finance"].id, report_key="budget_execution", fmt="xlsx", frequency="weekly",
                          locale="ar", next_run_at=now + timedelta(days=2)))
    for i in range(40):
        acc = rng.random() < 0.78
        db.add(AiSuggestion(kind="classify_request", input_summary="(demo)", engine="rules",
                            output={"type_key": rng.choice(list(KEYWORDS)), "confidence": 0.6}, accepted=acc if i < 34 else None,
                            created_at=now - timedelta(days=rng.uniform(0, 30))))
    db.commit()
    from app.search.semantic import reindex
    idx = reindex(db)
    return {"cases": len(cases), "escalated": escalated, "contracts": len(contracts), "citizens": [c.email for c in citizens],
            "integrity_tracking_code": DEMO_TRACKING_CODE, "semantic_index": idx}
