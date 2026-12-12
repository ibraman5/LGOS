import { useState } from "react";
import { useAuth } from "../auth";
import { api } from "../api";
import { BarChart } from "../charts";
import { useI18n } from "../i18n";
import { SV } from "../labels";
import { Badge, Card, ErrorNote, Field, Loader, Modal, PageHeader, Progress, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

export default function HR() {
  const { tr } = useI18n();
  const { can } = useAuth();
  const tabs: [string, string][] = [["leave", tr("الإجازات", "Leave")], ["attendance", tr("الحضور", "Attendance")], ["evaluations", tr("التقييم", "Evaluations")], ["recruitment", tr("التوظيف", "Recruitment")]];
  if (can("hr.payroll.prepare") || can("hr.payroll.approve")) tabs.push(["payroll", tr("الرواتب", "Payroll")]);
  const [tab, setTab] = useState(tabs[0][0]);
  return <>
    <PageHeader title={tr("الموارد البشرية", "Human resources")} sub={tr("الإجازات والحضور والتقييم والتوظيف والرواتب — مع فصل المهام بين من يرفع ومن يعتمد.", "Leave, attendance, evaluations, recruitment and payroll — with separation of duties between who raises and who approves.")} />
    <Tabs value={tab} onChange={setTab} items={tabs} />
    {tab === "leave" && <Leave />}{tab === "attendance" && <Attendance />}{tab === "evaluations" && <Evaluations />}
    {tab === "recruitment" && <Recruitment />}{tab === "payroll" && <Payroll />}
  </>;
}

function Leave() {
  const { tr, fmtDate, name } = useI18n();
  const { can, me } = useAuth();
  const { byId } = useUnits();
  const [st, setSt] = useState("pending");
  const list = useApi<any[]>("/api/hr/leave", { status: st || undefined });
  const [form, setForm] = useState<any>(null);
  const act = useAction();
  const decide = (id: number, approve: boolean) => act.run(async () => { await api(`/api/hr/leave/${id}/decide`, { body: { approve } }); list.reload(); });
  return <Card actions={<div className="row"><select value={st} onChange={(e) => setSt(e.target.value)} style={{ width: 150 }}><option value="pending">{tr("بانتظار القرار", "Pending")}</option><option value="approved">{tr("معتمدة", "Approved")}</option><option value="">{tr("الكل", "All")}</option></select>
    {can("hr.manage") && <button className="btn primary sm" onClick={() => setForm({ leave_type: "annual" })}>{tr("طلب إجازة", "Request leave")}</button>}</div>}>
    <ErrorNote error={act.error} />
    <Loader state={list}><Table rows={list.data ?? []} cols={[
      { key: "e", label: tr("الموظف", "Employee"), render: (r: any) => r.employee_name }, { key: "u", label: tr("الجهة", "Unit"), render: (r: any) => name(byId.get(r.unit_id)) },
      { key: "t", label: tr("النوع", "Type"), render: (r: any) => <SV v={r.leave_type} /> }, { key: "d", label: tr("الفترة", "Period"), render: (r: any) => `${fmtDate(r.start_date)} → ${fmtDate(r.end_date)}` },
      { key: "days", label: tr("الأيام", "Days"), num: true }, { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "approved" ? "ok" : r.status === "pending" ? "warn" : "bad"}><SV v={r.status} /></Badge> },
      { key: "a", label: "", render: (r: any) => r.status === "pending" && can("hr.manage") && r.requested_by !== me?.user.id ? <span className="row"><button className="btn sm primary" onClick={() => decide(r.id, true)}>{tr("اعتماد", "Approve")}</button><button className="btn sm" onClick={() => decide(r.id, false)}>{tr("رفض", "Reject")}</button></span> : null }]} /></Loader>
    {form && <Modal title={tr("طلب إجازة", "Leave request")} onClose={() => setForm(null)} footer={<button className="btn primary" onClick={() => act.run(async () => { await api("/api/hr/leave", { body: { ...form, employee_id: Number(form.employee_id) } }); setForm(null); list.reload(); })}>{tr("إرسال", "Submit")}</button>}>
      <div className="grid g2"><Field label={tr("رقم الموظف (المعرّف)", "Employee id")}><input value={form.employee_id ?? ""} onChange={(e) => setForm({ ...form, employee_id: e.target.value })} /></Field>
        <Field label={tr("النوع", "Type")}><select value={form.leave_type} onChange={(e) => setForm({ ...form, leave_type: e.target.value })}>{["annual", "sick", "emergency", "maternity", "unpaid", "official"].map((x) => <option key={x}>{x}</option>)}</select></Field>
        <Field label={tr("من", "From")}><input type="date" onChange={(e) => setForm({ ...form, start_date: e.target.value })} /></Field>
        <Field label={tr("إلى", "To")}><input type="date" onChange={(e) => setForm({ ...form, end_date: e.target.value })} /></Field></div>
      <ErrorNote error={act.error} /></Modal>}
  </Card>;
}

function Attendance() {
  const { tr, name, fmtPct } = useI18n();
  const { byId } = useUnits();
  const s = useApi<any>("/api/hr/attendance/summary", { days: 30 });
  return <Card title={tr("آخر 30 يوماً", "Last 30 days")}><Loader state={s}>{s.data && <Table rows={s.data.units} cols={[
    { key: "u", label: tr("الجهة", "Unit"), render: (r: any) => name(byId.get(r.unit_id)) },
    { key: "a", label: tr("نسبة الحضور", "Attendance"), sort: (r: any) => r.attendance_rate, render: (r: any) => <div style={{ minWidth: 140 }}><Progress value={(r.attendance_rate ?? 0) * 100} tone={r.attendance_rate < 0.96 ? "var(--warn)" : undefined} /><span className="small">{fmtPct(r.attendance_rate)}</span></div> },
    { key: "p", label: tr("الانضباط", "Punctuality"), num: true, render: (r: any) => fmtPct(r.punctuality_rate) },
    { key: "absent", label: tr("غياب (يوم)", "Absent days"), num: true }, { key: "late", label: tr("تأخر", "Late"), num: true }]} />}</Loader></Card>;
}

function Evaluations() {
  const { tr } = useI18n();
  const year = String(new Date().getFullYear() - 1);
  const e = useApi<any>("/api/hr/evaluations", { period: year });
  return <div className="grid g2">
    <Card title={`${tr("توزيع التقييم", "Rating distribution")} ${year}`}><Loader state={e}>{e.data && <BarChart data={Object.entries(e.data.distribution).map(([k, v]) => ({ label: `${k}★`, value: v as number }))} />}</Loader></Card>
    <Card title={tr("أعلى التقييمات", "Top rated")}><Loader state={e}>{e.data && <div className="list">{[...e.data.items].sort((a, b) => Number(b.score) - Number(a.score)).slice(0, 8).map((x: any) => <div key={x.id} className="row spread"><span>{x.employee_name}</span><b>{x.score}</b></div>)}</div>}</Loader></Card>
  </div>;
}

function Recruitment() {
  const { tr, name, fmtDate } = useI18n();
  const { byId } = useUnits();
  const { can } = useAuth();
  const v = useApi<any[]>("/api/hr/vacancies");
  const act = useAction();
  const stage = (id: number, s: string) => act.run(async () => { await api(`/api/hr/applicants/${id}/stage`, { body: { stage: s } }); v.reload(); });
  return <div className="stack"><ErrorNote error={act.error} /><Loader state={v}>{(v.data ?? []).map((x) => (
    <Card key={x.id} title={<>{name({ name_ar: x.title_ar, name_en: x.title_en })} · {name(byId.get(x.unit_id))} <span className="num small faint">{x.ref}</span></>} actions={<Badge tone={x.status === "open" ? "info" : "ok"}><SV v={x.status} /></Badge>}>
      <div className="small muted">{x.requirements} · {tr("يغلق", "closes")} {fmtDate(x.closes_on)}</div>
      <div className="list">{x.applicants.map((a: any) => <div key={a.id} className="row spread"><span>{a.full_name} <span className="faint small">{a.score}</span></span>
        <span className="row"><Badge><SV v={a.stage} /></Badge>{can("hr.recruit") && !["hired", "rejected"].includes(a.stage) && x.status === "open" && <>
          <button className="btn sm" onClick={() => stage(a.id, "interview")}>{tr("مقابلة", "Interview")}</button>
          <button className="btn sm primary" onClick={() => stage(a.id, "hired")}>{tr("تعيين", "Hire")}</button>
          <button className="btn sm ghost" onClick={() => stage(a.id, "rejected")}>{tr("استبعاد", "Reject")}</button></>}</span></div>)}</div>
    </Card>))}</Loader></div>;
}

function Payroll() {
  const { tr, fmtMoney, fmtNum } = useI18n();
  const { can, me } = useAuth();
  const runs = useApi<any[]>("/api/hr/payroll");
  const [period, setPeriod] = useState(() => new Date().toISOString().slice(0, 7));
  const [warn, setWarn] = useState<string[]>([]);
  const act = useAction();
  const step = (id: number, s: string) => act.run(async () => { const r = await api(`/api/hr/payroll/${id}/${s}`, { method: "POST" }); setWarn(r.warnings ?? []); runs.reload(); });
  return <Card actions={can("hr.payroll.prepare") && <div className="row"><input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} style={{ width: 170 }} />
    <button className="btn primary sm" onClick={() => act.run(async () => { await api("/api/hr/payroll", { body: { period } }); runs.reload(); })}>{tr("إعداد المسير", "Prepare payroll")}</button></div>}>
    <ErrorNote error={act.error} />{warn.length > 0 && <div className="notice warn">{warn.map((w) => <div key={w}>{w}</div>)}</div>}
    <Loader state={runs}><Table rows={runs.data ?? []} cols={[{ key: "period", label: tr("الشهر", "Period") }, { key: "employees", label: tr("الموظفون", "Employees"), num: true, render: (r: any) => fmtNum(r.employees) },
      { key: "g", label: tr("الإجمالي", "Gross"), num: true, render: (r: any) => fmtMoney(r.total_gross) }, { key: "n", label: tr("الصافي", "Net"), num: true, render: (r: any) => fmtMoney(r.total_net) },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "posted" ? "ok" : r.status === "approved" ? "info" : "brand"}><SV v={r.status} /></Badge> },
      { key: "x", label: "", render: (r: any) => <span className="row">
        {r.status === "draft" && can("hr.payroll.approve") && r.prepared_by !== me?.user.id && <button className="btn sm primary" onClick={() => step(r.id, "approve")}>{tr("اعتماد", "Approve")}</button>}
        {r.status === "approved" && <button className="btn sm" onClick={() => step(r.id, "post")}>{tr("ترحيل للميزانية", "Post to budget")}</button>}</span> }]} /></Loader>
  </Card>;
}

export function EmployeeLink({ id }: { id: number }) { return <a href={`/hr?employee=${id}`}>#{id}</a>; }
