import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Locale = "ar" | "en";

const AR: Record<string, string> = {
  app_name: "نظام تشغيل الحكومة المحلية",
  demo_sign_in_hint: "للتجربة: governor",
  demo_password_hint: "كلمة المرور التجريبية: Demo#Valley2026",
  demo_banner: "بيانات تجريبية لحكومة وهمية — لا تمثل جهة حقيقية",
  sign_in: "تسجيل الدخول", username: "اسم المستخدم", password: "كلمة المرور", mfa_code: "رمز التحقق",
  verify: "تحقق", sign_out: "تسجيل الخروج", language: "English", theme: "المظهر",
  nav_command: "مركز القيادة", nav_ops: "مركز العمليات", nav_org: "الهيكل المؤسسي", nav_restructuring: "إعادة الهيكلة",
  nav_simulator: "محاكي القرارات", nav_memory: "الذاكرة المؤسسية", nav_advisor: "المستشار الذكي", nav_projects: "المشاريع",
  nav_finance: "المالية", nav_cases: "المعاملات والتراخيص", nav_workflows: "تصميم مسارات العمل", nav_procurement: "المشتريات والعقود", nav_hr: "الموارد البشرية",
  nav_companies: "الشركات", nav_safety: "السلامة العامة", nav_group_govern: "الحوكمة والمساءلة", nav_oversight: "الرقابة والنزاهة",
  nav_judiciary: "القضاء", nav_legislation: "اللوائح المحلية", nav_reports: "التقارير", nav_admin: "الإدارة والصلاحيات", nav_group_decide: "القرار", nav_group_operate: "التشغيل",
  nav_group_system: "النظام",
  loading: "جارٍ التحميل…", error: "تعذر التحميل", retry: "إعادة المحاولة", empty: "لا توجد بيانات",
  save: "حفظ", cancel: "إلغاء", create: "إنشاء", submit: "تقديم", approve: "اعتماد", reject: "رفض", execute: "تنفيذ",
  preview: "معاينة الأثر", close: "إغلاق", edit: "تعديل", delete: "حذف", add: "إضافة", search: "بحث", run: "تشغيل",
  details: "التفاصيل", status: "الحالة", note: "ملاحظة", justification: "المبررات", title: "العنوان", date: "التاريخ",
  unit: "الوحدة", units: "الوحدات", district: "الحي", all: "الكل", yes: "نعم", no: "لا", source: "المصدر",
  sources: "المصادر", year: "السنة", total: "الإجمالي", actions: "إجراءات", open_link: "فتح",
  // command center
  cc_title: "مركز القيادة التنفيذي", cc_sub: "الصورة الكاملة للحكومة المحلية، مع الانتقال من كل مؤشر إلى مصدره",
  kpi_budget_exec: "تنفيذ الميزانية", kpi_expected: "المتوقع حتى الآن", kpi_open_requests: "طلبات مفتوحة",
  kpi_overdue: "متأخرة", kpi_delayed_projects: "مشاريع متعثرة", kpi_active_incidents: "أزمات قائمة",
  kpi_overdue_directives: "توجيهات متأخرة", insights: "ملاحظات مبنية على البيانات", approvals: "بانتظار قرارك",
  performance: "أداء الجهات", score: "المؤشر المركب", sla: "الالتزام بالمدة", satisfaction: "الرضا",
  execution: "تنفيذ الميزانية", delayed: "مشاريع متأخرة", overdue_col: "طلبات متأخرة", of_n: "من", active_n: "قائمة", open_n: "مفتوحة", headcount: "الموظفون", service_trend: "جودة الخدمة – آخر 6 أشهر",
  monthly_spend: "الإنفاق الشهري", strategic_projects: "المشاريع الاستراتيجية", progress: "الإنجاز",
  planned: "المخطط", districts: "الأحياء", recent_decisions: "قرارات سابقة ونتائجها", review_due: "قرارات حان موعد مراجعتها",
  directives: "التوجيهات", revenue: "الإيرادات", allocated: "المعتمد", spent: "المصروف",
  // ops
  ops_title: "مركز العمليات المحلي", layers: "الطبقات", layer_districts: "الأحياء والحدود", layer_requests: "الطلبات",
  layer_complaints: "الشكاوى", layer_projects: "المشاريع", layer_violations: "المخالفات", layer_incidents: "الأزمات",
  layer_facilities: "المرافق", live_feed: "البث المباشر", incidents: "الأزمات والحوادث", new_incident: "أزمة جديدة",
  severity: "الخطورة", category: "التصنيف", pick_on_map: "انقر على الخريطة لتحديد الموقع", period: "الفترة",
  days: "يوم", requests_24h: "طلبات آخر 24 ساعة", open_violations: "مخالفات مفتوحة", add_update: "إضافة تحديث",
  resolve: "إغلاق الأزمة", nearby: "في المحيط",
  // org
  org_title: "الهيكل المؤسسي", rel_admin: "التبعية الإدارية", rel_financial: "التبعية المالية", rel_oversight: "التبعية الرقابية",
  children: "الوحدات التابعة", positions: "المناصب", budget_lines: "بنود الميزانية", history: "السجل التاريخي",
  timeline: "الخط الزمني", mandate: "الاختصاص", independent: "جهة مستقلة", restricted: "مقيد الاطلاع",
  archived: "مؤرشفة", show_archived: "إظهار المؤرشفة", parent: "الجهة الأعلى", handover: "ملف التسليم",
  // restructuring
  rs_title: "محرك إعادة الهيكلة", rs_sub: "كل تغيير هيكلي ينقل الميزانيات والموظفين والصلاحيات والمعاملات معه، بعد معاينة واعتماد من شخص آخر",
  new_plan: "خطة جديدة", operations: "العمليات", add_operation: "إضافة عملية", op_type: "نوع العملية",
  op_merge_units: "دمج وحدات", op_split_unit: "تقسيم وحدة", op_move_unit: "نقل تبعية", op_detach_to_head: "إلحاق بالحاكم",
  op_create_unit: "إنشاء وحدة", op_rename_unit: "إعادة تسمية", op_convert_to_authority: "تحويل إلى هيئة",
  op_convert_to_company: "تحويل إلى شركة", op_archive_unit: "أرشفة وحدة", sources_units: "الوحدات المدمجة",
  target: "الوحدة المستقبِلة", impact: "الأثر المتوقع", budget_moved: "ميزانية منقولة", employees_moved: "موظفون منقولون",
  assignments_changed: "صلاحيات معدلة", warnings: "تنبيهات", invariants: "فحوص السلامة", budget_preserved: "مجموع الميزانية محفوظ",
  records_preserved: "سجلات الموظفين محفوظة", problems: "مشكلات تمنع التنفيذ", report_details_unavailable: "تفاصيل التقرير غير متاحة", plan_status_draft: "مسودة",
  plan_status_submitted: "مقدمة", plan_status_approved: "معتمدة", plan_status_rejected: "مرفوضة",
  plan_status_executed: "منفذة", plan_status_failed: "فشلت", return_draft: "إعادة إلى مسودة",
  // simulator
  sim_title: "محاكي القرارات", sim_sub: "جرّب القرار قبل اعتماده. الأرقام من بيانات النظام الفعلية، والافتراضات ظاهرة وقابلة للتعديل",
  scenario: "السيناريو", inputs: "المدخلات", assumptions: "الافتراضات", conservative: "متحفظ", base: "أساسي",
  optimistic: "متفائل", financial: "الأثر المالي", administrative: "الأثر الإداري", operational: "الأثر التشغيلي",
  risks: "المخاطر", to_plan: "تحويل إلى خطة هيكلة", to_decision: "تسجيل كمسودة قرار", save_scenario: "حفظ السيناريو",
  saved_scenarios: "سيناريوهات محفوظة", caveat: "تنبيه", pct: "النسبة", mode: "النمط", corporatize: "شركة حكومية",
  outsource: "إسناد للقطاع الخاص", protect_payroll: "حماية الرواتب", staffing: "الوظائف",
  // memory
  mem_title: "الذاكرة المؤسسية", mem_sub: "القرارات ومبرراتها ونتائجها الفعلية، والتوجيهات، والدروس – حتى لا تبدأ أي إدارة من الصفر",
  decisions: "القرارات", lessons: "الدروس المستفادة", handovers: "ملفات التسليم", new_decision: "قرار جديد",
  context: "السياق", decision_text: "نص القرار", rationale: "المبررات", expected_outcomes: "النتائج المتوقعة",
  outcomes: "النتائج الفعلية", record_outcome: "تسجيل نتيجة", metric: "المؤشر", expected: "المتوقع", actual: "الفعلي",
  assessment: "التقييم", propose: "رفع للاعتماد", issue_directive: "إصدار توجيه", due_date: "موعد الإنجاز",
  update_progress: "تحديث الإنجاز", overdue: "متأخر", review_date: "موعد المراجعة", generate_handover: "توليد ملف تسليم",
  // advisor
  adv_title: "المستشار الذكي للحكومة المحلية", adv_placeholder: "اسأل عن الميزانية، أداء الجهات، أثر دمج أو خصخصة، احتياجات الأحياء…",
  adv_disclaimer: "مخرجات استشارية مبنية على بيانات النظام وصلاحياتك؛ ليست قراراً ملزماً ولا رأياً قانونياً.",
  adv_not_configured: "لم يُضبط مزود النموذج اللغوي بعد. يضبطه مسؤول النظام في ملف ‎.env‎ على الخادم.",
  tools_used: "الأدوات المستخدمة", send: "إرسال", new_chat: "محادثة جديدة", thinking: "يحلل البيانات…",
  delete_chat: "حذف المحادثة", delete_chat_confirm: "هل تريد حذف هذه المحادثة المحفوظة؟ ستُحذف رسائلها أيضاً ولا يمكن التراجع عن ذلك.",
  deleting: "جارٍ الحذف…",
  // admin
  adm_title: "الإدارة والصلاحيات", modules: "سجل الوحدات", roles: "الأدوار", users: "المستخدمون", audit: "سجل التدقيق",
  settings: "الملف المؤسسي", delegation: "التفويض", verify_chain: "التحقق من سلامة السجل", enabled: "مفعلة",
  depends_on: "تعتمد على", installed: "مثبتة", planned_phase: "مرحلة لاحقة", permissions: "الصلاحيات",
  assign_role: "إسناد دور", scope: "النطاق", whole_government: "الحكومة كاملة", valid_until: "صالح حتى",
  revoke: "سحب", delegate: "تفويض", my_assignments: "إسناداتي", new_role: "دور جديد", new_user: "مستخدم جديد",
  full_name: "الاسم الكامل", unit_head: "رئيس الوحدة", enable_mfa: "تفعيل التحقق الثنائي",
  // projects / finance
  projects_title: "المشاريع والبنية التحتية", finance_title: "المالية والميزانية", cost_variance: "انحراف التكلفة",
  delay_days: "أيام التأخير", planned_cost: "التكلفة المخططة", actual_cost: "التكلفة الفعلية", only_delayed: "المتعثرة فقط",
  lineage: "مسار الاعتماد", by_category: "حسب الفئة", by_unit: "حسب الجهة",
};

const EN: Record<string, string> = {
  app_name: "Local Government Operating System",
  demo_sign_in_hint: "Demo account: governor",
  demo_password_hint: "Demo password: Demo#Valley2026",
  demo_banner: "Demo data for a fictional government – not a real entity",
  sign_in: "Sign in", username: "Username", password: "Password", mfa_code: "Verification code", verify: "Verify",
  sign_out: "Sign out", language: "العربية", theme: "Theme",
  nav_command: "Command center", nav_ops: "Operations center", nav_org: "Organisation", nav_restructuring: "Restructuring",
  nav_simulator: "Policy simulator", nav_memory: "Institutional memory", nav_advisor: "AI advisor", nav_projects: "Projects",
  nav_finance: "Finance", nav_cases: "Cases & permits", nav_workflows: "Workflow designer", nav_procurement: "Procurement & contracts", nav_hr: "Human resources",
  nav_companies: "Companies", nav_safety: "Public safety", nav_group_govern: "Governance & accountability", nav_oversight: "Oversight & integrity",
  nav_judiciary: "Courts", nav_legislation: "Local regulations", nav_reports: "Reports", nav_admin: "Administration", nav_group_decide: "Decide", nav_group_operate: "Operate",
  nav_group_system: "System",
  loading: "Loading…", error: "Could not load", retry: "Retry", empty: "No data", save: "Save", cancel: "Cancel",
  create: "Create", submit: "Submit", approve: "Approve", reject: "Reject", execute: "Execute", preview: "Preview impact",
  close: "Close", edit: "Edit", delete: "Delete", add: "Add", search: "Search", run: "Run", details: "Details",
  status: "Status", note: "Note", justification: "Justification", title: "Title", date: "Date", unit: "Unit",
  units: "Units", district: "District", all: "All", yes: "Yes", no: "No", source: "Source", sources: "Sources",
  year: "Year", total: "Total", actions: "Actions", open_link: "Open",
  cc_title: "Executive Command Center", cc_sub: "The whole government at a glance – every figure opens its source",
  kpi_budget_exec: "Budget execution", kpi_expected: "expected by now", kpi_open_requests: "Open requests",
  kpi_overdue: "overdue", kpi_delayed_projects: "Delayed projects", kpi_active_incidents: "Active incidents",
  kpi_overdue_directives: "Overdue directives", insights: "Data-driven observations", approvals: "Awaiting your decision",
  performance: "Performance by body", score: "Composite score", sla: "On-time", satisfaction: "Satisfaction",
  execution: "Execution", delayed: "Delayed projects", overdue_col: "Overdue requests", of_n: "of", active_n: "active", open_n: "open", headcount: "Staff", service_trend: "Service quality – last 6 months",
  monthly_spend: "Monthly spend", strategic_projects: "Strategic projects", progress: "Progress", planned: "Planned",
  districts: "Districts", recent_decisions: "Past decisions and their outcomes", review_due: "Decisions due for review",
  directives: "Directives", revenue: "Revenue", allocated: "Allocated", spent: "Spent",
  ops_title: "Local Operations Center", layers: "Layers", layer_districts: "Districts & boundaries", layer_requests: "Requests",
  layer_complaints: "Complaints", layer_projects: "Projects", layer_violations: "Violations", layer_incidents: "Incidents",
  layer_facilities: "Facilities", live_feed: "Live feed", incidents: "Incidents & crises", new_incident: "New incident",
  severity: "Severity", category: "Category", pick_on_map: "Click the map to set the location", period: "Period",
  days: "days", requests_24h: "Requests, last 24h", open_violations: "Open violations", add_update: "Add update",
  resolve: "Resolve", nearby: "Nearby",
  org_title: "Organisation", rel_admin: "Administrative", rel_financial: "Financial", rel_oversight: "Oversight",
  children: "Sub-units", positions: "Positions", budget_lines: "Budget lines", history: "History", timeline: "Timeline",
  mandate: "Mandate", independent: "Independent body", restricted: "Restricted", archived: "Archived",
  show_archived: "Show archived", parent: "Parent", handover: "Handover brief",
  rs_title: "Restructuring engine", rs_sub: "Every structural change carries budgets, staff, permissions and records with it – previewed, then approved by someone else",
  new_plan: "New plan", operations: "Operations", add_operation: "Add operation", op_type: "Operation",
  op_merge_units: "Merge units", op_split_unit: "Split unit", op_move_unit: "Move / re-link", op_detach_to_head: "Attach to governor",
  op_create_unit: "Create unit", op_rename_unit: "Rename", op_convert_to_authority: "Convert to authority",
  op_convert_to_company: "Convert to company", op_archive_unit: "Archive unit", sources_units: "Units merged",
  target: "Receiving unit", impact: "Expected impact", budget_moved: "Budget moved", employees_moved: "Staff moved",
  assignments_changed: "Permissions changed", warnings: "Warnings", invariants: "Integrity checks",
  budget_preserved: "Budget total preserved", records_preserved: "Staff records preserved", problems: "Blocking problems",
  report_details_unavailable: "Report details are unavailable.",
  plan_status_draft: "Draft", plan_status_submitted: "Submitted", plan_status_approved: "Approved",
  plan_status_rejected: "Rejected", plan_status_executed: "Executed", plan_status_failed: "Failed", return_draft: "Return to draft",
  sim_title: "Policy simulator", sim_sub: "Try a decision before taking it. Figures come from live data; assumptions are visible and editable",
  scenario: "Scenario", inputs: "Inputs", assumptions: "Assumptions", conservative: "Conservative", base: "Base",
  optimistic: "Optimistic", financial: "Financial impact", administrative: "Administrative impact",
  operational: "Operational impact", risks: "Risks", to_plan: "Turn into restructuring plan", to_decision: "Record as draft decision",
  save_scenario: "Save scenario", saved_scenarios: "Saved scenarios", caveat: "Note", pct: "Percentage", mode: "Mode",
  corporatize: "Government company", outsource: "Private contractor", protect_payroll: "Protect payroll", staffing: "Staffing",
  mem_title: "Institutional memory", mem_sub: "Decisions, their reasons and real outcomes, directives and lessons – so no administration starts from zero",
  decisions: "Decisions", lessons: "Lessons learned", handovers: "Handover briefs", new_decision: "New decision",
  context: "Context", decision_text: "Decision", rationale: "Rationale", expected_outcomes: "Expected outcomes",
  outcomes: "Actual outcomes", record_outcome: "Record outcome", metric: "Metric", expected: "Expected", actual: "Actual",
  assessment: "Assessment", propose: "Propose for approval", issue_directive: "Issue directive", due_date: "Due date",
  update_progress: "Update progress", overdue: "Overdue", review_date: "Review date", generate_handover: "Generate handover brief",
  adv_title: "Local Government AI Advisor", adv_placeholder: "Ask about budgets, performance, the effect of a merger or privatisation, district needs…",
  adv_disclaimer: "Advisory output based on system data and your permissions; not a binding decision or legal opinion.",
  adv_not_configured: "No language-model provider is configured yet. The system administrator sets it in the server's .env file.",
  tools_used: "Tools used", send: "Send", new_chat: "New conversation", thinking: "Analysing the data…",
  delete_chat: "Delete conversation", delete_chat_confirm: "Delete this saved conversation? Its messages will also be deleted, and this cannot be undone.",
  deleting: "Deleting…",
  adm_title: "Administration", modules: "Module registry", roles: "Roles", users: "Users", audit: "Audit log",
  settings: "Government profile", delegation: "Delegation", verify_chain: "Verify log integrity", enabled: "Enabled",
  depends_on: "Depends on", installed: "Installed", planned_phase: "Later phase", permissions: "Permissions",
  assign_role: "Assign role", scope: "Scope", whole_government: "Whole government", valid_until: "Valid until",
  revoke: "Revoke", delegate: "Delegate", my_assignments: "My assignments", new_role: "New role", new_user: "New user",
  full_name: "Full name", unit_head: "Unit head", enable_mfa: "Enable two-factor sign-in",
  projects_title: "Projects & infrastructure", finance_title: "Finance & budget", cost_variance: "Cost variance",
  delay_days: "Delay (days)", planned_cost: "Planned cost", actual_cost: "Actual cost", only_delayed: "Delayed only",
  lineage: "Funding lineage", by_category: "By category", by_unit: "By body",
};

type Ctx = { locale: Locale; t: (k: string) => string; setLocale: (l: Locale) => void; dir: "rtl" | "ltr";
  name: (o: { name_ar?: string; name_en?: string } | null | undefined) => string; fmtNum: (n: number | null | undefined, d?: number) => string;
  fmtMoney: (n: number | string | null | undefined) => string; fmtPct: (n: number | null | undefined) => string; fmtDate: (s?: string | null) => string; tr: (ar: string, en: string) => string };

const I18n = createContext<Ctx>(null as unknown as Ctx);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => {
    try { return (localStorage.getItem("lgos_locale") as Locale) || "ar"; } catch { return "ar"; }
  });
  const dir = locale === "ar" ? "rtl" : "ltr";
  useEffect(() => {
    document.documentElement.lang = locale;
    document.documentElement.dir = dir;
  }, [locale, dir]);
  const value = useMemo<Ctx>(() => {
    const dict = locale === "ar" ? AR : EN;
    const nf = new Intl.NumberFormat(locale === "ar" ? "ar-SA-u-nu-latn" : "en-US");
    return {
      locale, dir,
      t: (k) => dict[k] ?? EN[k] ?? k,
      setLocale: (l) => { setLocaleState(l); try { localStorage.setItem("lgos_locale", l); } catch { /* storage unavailable */ } },
      name: (o) => (o ? (locale === "ar" ? o.name_ar || o.name_en : o.name_en || o.name_ar) || "" : ""),
      fmtNum: (n, d = 0) => (n === null || n === undefined || Number.isNaN(n) ? "–" : new Intl.NumberFormat(locale === "ar" ? "ar-SA-u-nu-latn" : "en-US", { maximumFractionDigits: d, minimumFractionDigits: d }).format(n)),
      fmtMoney: (v) => {
        if (v === null || v === undefined || v === "") return "–";
        const n = Number(v);
        const abs = Math.abs(n);
        if (abs >= 1e9) return `${nf.format(Math.round(n / 1e8) / 10)} ${locale === "ar" ? "مليار" : "B"}`;
        if (abs >= 1e6) return `${nf.format(Math.round(n / 1e5) / 10)} ${locale === "ar" ? "مليون" : "M"}`;
        if (abs >= 1e3) return `${nf.format(Math.round(n / 1e3))} ${locale === "ar" ? "ألف" : "K"}`;
        return nf.format(Math.round(n));
      },
      fmtPct: (n) => (n === null || n === undefined ? "–" : `${nf.format(Math.round(n * 1000) / 10)}%`),
      tr: (ar, en) => (locale === "ar" ? ar : en),
      fmtDate: (s) => (s ? new Date(s).toLocaleDateString(locale === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB", { year: "numeric", month: "short", day: "numeric" }) : "–"),
    };
  }, [locale, dir]);
  return <I18n.Provider value={value}>{children}</I18n.Provider>;
}

export const useI18n = () => useContext(I18n);
