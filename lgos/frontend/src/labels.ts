// Bilingual labels for raw data keys and values shown in generic views (map popups, simulator details).
const L: Record<string, [string, string]> = {
  code: ["الرمز", "Code"], ref: ["المرجع", "Reference"], status: ["الحالة", "Status"], kind: ["النوع", "Kind"], type: ["الخدمة", "Service"],
  source: ["المصدر", "Source"], priority: ["الأولوية", "Priority"], overdue: ["متأخر", "Overdue"], created_at: ["التاريخ", "Date"],
  district_id: ["الحي", "District"], unit_id: ["الجهة", "Unit"], population: ["السكان", "Population"], capacity: ["السعة", "Capacity"],
  progress: ["الإنجاز %", "Progress %"], planned_progress: ["المخطط %", "Planned %"], planned_cost: ["التكلفة المخططة", "Planned cost"],
  strategic: ["استراتيجي", "Strategic"], delayed: ["متأخر", "Delayed"], severity: ["الخطورة", "Severity"], started_at: ["البداية", "Started"],
  category: ["الفئة", "Category"], open_requests: ["طلبات مفتوحة", "Open requests"], overdue_requests: ["طلبات متأخرة", "Overdue requests"],
  requests_per_10k: ["طلبات لكل 10 آلاف", "Requests per 10k"], open_violations: ["مخالفات مفتوحة", "Open violations"],
  active_projects: ["مشاريع نشطة", "Active projects"], complaints: ["شكاوى", "Complaints"], incidents: ["حوادث", "Incidents"],
  investment_per_capita: ["الاستثمار للفرد", "Investment per resident"], fine_amount: ["الغرامة", "Fine"], lead_unit_id: ["الجهة القائدة", "Lead unit"],
  open: ["مفتوح", "open"], in_progress: ["قيد التنفيذ", "in progress"], closed: ["مغلق", "closed"], rejected: ["مرفوض", "rejected"],
  confirmed: ["مؤكدة", "confirmed"], resolved: ["معالجة", "resolved"], dismissed: ["ملغاة", "dismissed"], active: ["نشط", "active"],
  monitoring: ["تحت المتابعة", "monitoring"], low: ["منخفضة", "low"], medium: ["متوسطة", "medium"], high: ["عالية", "high"],
  inspection: ["جولة رقابية", "inspection"], citizen: ["مواطن", "citizen"], ai_detection: ["رصد آلي", "AI detection"],
  illegal_dumping: ["رمي مخلفات", "illegal dumping"], building: ["مخالفة بناء", "building"], encroachment: ["تعدٍّ", "encroachment"],
  health: ["صحية", "health"], signage: ["لوحات", "signage"], school: ["مدرسة", "school"], hospital: ["مستشفى", "hospital"], clinic: ["مركز صحي", "clinic"],
  park: ["حديقة", "park"], service_center: ["مركز خدمات", "service centre"], police_station: ["مركز شرطة", "police station"],
  request: ["طلب", "request"], complaint: ["شكوى", "complaint"], report: ["بلاغ", "report"], true: ["نعم", "yes"], false: ["لا", "no"],
  in_scope: ["ضمن النطاق", "in scope"], total: ["الإجمالي", "total"], before: ["قبل", "before"], after: ["بعد", "after"],
  submitted: ["مقدمة", "submitted"], in_review: ["قيد المراجعة", "in review"], returned: ["معادة للتصحيح", "returned"],
  approved: ["معتمد", "approved"], cancelled: ["ملغى", "cancelled"], draft: ["مسودة", "draft"], posted: ["مُرحّل", "posted"],
  awarded: ["مُرسى", "awarded"], evaluation: ["قيد التقييم", "evaluation"], tendering: ["قيد الطرح", "tendering"], pending: ["معلّق", "pending"],
  executed: ["منفذ", "executed"], proposed: ["مقترح", "proposed"], completed: ["مكتمل", "completed"], terminated: ["منتهٍ", "terminated"],
  responded: ["تم الرد", "responded"], implementing: ["قيد التنفيذ", "implementing"], escalated: ["مصعّد", "escalated"],
  filed: ["مقيدة", "filed"], scheduled: ["مجدولة", "scheduled"], in_session: ["منظورة", "in session"], judgment: ["صدر الحكم", "judgment"],
  enacted: ["نافذة", "enacted"], council_review: ["لدى المجلس", "council review"], repealed: ["ملغاة", "repealed"],
  received: ["مستلم", "received"], assessing: ["قيد التقييم", "assessing"], investigating: ["قيد التحقيق", "investigating"],
  in_service: ["في الخدمة", "in service"], maintenance: ["صيانة", "maintenance"], disposed: ["مستبعد", "disposed"], suspended: ["موقوف", "suspended"],
  booked: ["محجوز", "booked"], attended: ["حضر", "attended"], filled: ["مشغول", "filled"], vacant: ["شاغر", "vacant"],
  applied: ["متقدم", "applied"], screening: ["فرز", "screening"], interview: ["مقابلة", "interview"], hired: ["معيّن", "hired"],
  annual: ["سنوية", "annual"], sick: ["مرضية", "sick"], emergency: ["اضطرارية", "emergency"], unpaid: ["بدون راتب", "unpaid"],
  payroll: ["الرواتب", "payroll"], operations: ["التشغيل", "operations"], capital: ["المشاريع الرأسمالية", "capital"],
  programs: ["البرامج", "programs"], company_subsidy: ["دعم الشركات", "company subsidy"], year: ["السنة", "year"], spent: ["المصروف", "spent"],
  allocated: ["المعتمد", "allocated"], execution: ["نسبة التنفيذ", "execution"], services: ["الخدمات", "services"], requests: ["الطلبات", "requests"],
  projects: ["المشاريع", "projects"], contracts: ["العقود", "contracts"], value: ["القيمة", "value"], employees: ["الموظفون", "employees"],
  directives: ["التوجيهات", "directives"], findings: ["الملاحظات", "findings"], median_days_to_judgment: ["الوسيط حتى الحكم (يوم)", "median days to judgment"],
  finance: ["المالية", "finance"], hr: ["الموارد البشرية", "HR"], procurement: ["المشتريات", "procurement"], memory: ["الذاكرة المؤسسية", "memory"],
  workflow: ["المعاملات", "cases"], oversight: ["الرقابة", "oversight"], judiciary: ["القضاء", "courts"],
  conservative: ["متحفظ", "conservative"], base: ["أساسي", "base"], optimistic: ["متفائل", "optimistic"],
};

export function label(key: string, locale: string): string {
  const x = L[key];
  return x ? (locale === "ar" ? x[0] : x[1]) : key.replace(/_/g, " ");
}

export function value(v: unknown, locale: string): string {
  if (v === null || v === undefined) return "–";
  const s = String(v);
  const x = L[s];
  return x ? (locale === "ar" ? x[0] : x[1]) : s;
}

import { createElement } from "react";
import { useI18n } from "./i18n";

/** Renders a raw status/enum value in the user's language. */
export function SV({ v }: { v: unknown }) {
  const { locale } = useI18n();
  return createElement("span", null, value(v, locale));
}
