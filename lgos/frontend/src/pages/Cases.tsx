import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ArrowDown, ArrowUp, Camera, CheckCircle2, FileUp, Plus, Sparkles, Trash2 } from "lucide-react";
import { api, upload } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { SV } from "../labels";
import { Badge, Card, ErrorNote, Field, Kpi, Loader, Modal, PageHeader, StatusBadge, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

const ACTION_LABEL: Record<string, [string, string]> = {
  submit: ["تقديم", "Submitted"], approve: ["اعتماد", "Approved"], return: ["إعادة للمتقدم", "Returned"], reject: ["رفض", "Rejected"],
  resubmit: ["إعادة تقديم", "Resubmitted"], escalate: ["تصعيد", "Escalated"], cancel: ["إلغاء", "Cancelled"], pay: ["دفع", "Payment"],
};

export function caseStatus(tr: (a: string, e: string) => string, s: string) {
  const m: Record<string, [string, string]> = { submitted: ["مقدمة", "Submitted"], in_review: ["قيد المراجعة", "In review"],
    returned: ["معادة للمتقدم", "Returned"], approved: ["معتمدة", "Approved"], rejected: ["مرفوضة", "Rejected"], cancelled: ["ملغاة", "Cancelled"] };
  return m[s] ? tr(...m[s]) : s;
}

export function Cases() {
  const { tr, name, fmtDate, fmtNum } = useI18n();
  const { can, has } = useAuth();
  const nav = useNavigate();
  const [tab, setTab] = useState<"open" | "overdue" | "all" | "ai">("open");
  const [q, setQ] = useState("");
  const [intake, setIntake] = useState(false);
  const stats = useApi<any>("/api/workflow/stats");
  const list = useApi<any[]>(tab === "ai" ? null : "/api/workflow/cases", { status: tab === "open" ? "open" : undefined, overdue: tab === "overdue" || undefined, q: q || undefined });
  return (
    <>
      <PageHeader title={tr("المعاملات والتراخيص", "Cases & permits")} sub={tr("كل طلب يمر بمراحل محددة لكل مرحلة جهة ومدة؛ التأخير يُصعَّد تلقائياً.", "Each application moves through defined stages with an owner and a deadline; delays escalate automatically.")}
        actions={<div className="row">
          {can("workflow.design") && <a className="btn" href="/workflows">{tr("تصميم المسارات", "Design workflows")}</a>}
          {can("workflow.process") && <button className="btn primary" onClick={() => setIntake(true)}><Plus size={16} />{tr("استقبال طلب", "Counter intake")}</button>}
        </div>} />
      <Loader state={stats}>{stats.data && <div className="grid g4">
        <Kpi label={tr("مفتوحة", "Open")} value={fmtNum(stats.data.open)} />
        <Kpi label={tr("متأخرة عن المدة", "Past deadline")} value={fmtNum(stats.data.overdue)} tone={stats.data.overdue ? "warn" : "ok"} />
        <Kpi label={tr("مُصعَّدة", "Escalated")} value={fmtNum(stats.data.escalated)} tone={stats.data.escalated ? "bad" : undefined} />
        <Kpi label={tr("أنواع الخدمات", "Services")} value={fmtNum(stats.data.services.length)} />
      </div>}</Loader>
      {stats.data?.services?.length > 0 && <Card title={tr("الأداء حسب الخدمة", "Performance by service")}>
        <Table rows={stats.data.services} cols={[
          { key: "n", label: tr("الخدمة", "Service"), render: (r: any) => name(r) },
          { key: "open", label: tr("مفتوحة", "Open"), num: true }, { key: "overdue", label: tr("متأخرة", "Overdue"), num: true, render: (r: any) => r.overdue ? <Badge tone="warn">{r.overdue}</Badge> : 0 },
          { key: "approved", label: tr("معتمدة", "Approved"), num: true }, { key: "rejected", label: tr("مرفوضة", "Rejected"), num: true },
          { key: "avg", label: tr("متوسط الدورة (يوم)", "Avg cycle (days)"), num: true, render: (r: any) => r.avg_cycle_days ?? "–" }]} />
      </Card>}
      <Card>
        <div className="row spread" style={{ marginBottom: 10 }}>
          <Tabs value={tab} onChange={setTab} items={[["open", tr("المفتوحة", "Open")], ["overdue", tr("المتأخرة", "Overdue")], ["all", tr("الكل", "All")],
            ...(has("analytics") && can("analytics.use") ? [["ai", <span key="ai" className="row"><Sparkles size={14} />{tr("مساعدة ذكية", "AI assist")}</span>] as ["ai", any]] : [])]} />
          {tab !== "ai" && <input className="input" style={{ maxWidth: 260 }} placeholder={tr("بحث بالرقم أو الاسم", "Search ref or name")} value={q} onChange={(e) => setQ(e.target.value)} />}
        </div>
        {tab === "ai" ? <AiAssist /> : <Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => nav(`/cases/${r.id}`)} cols={[
          { key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> },
          { key: "svc", label: tr("الخدمة", "Service"), render: (r: any) => name(r.service) },
          { key: "app", label: tr("المتقدم", "Applicant"), render: (r: any) => <>{r.applicant_name} {r.channel === "portal" && <Badge tone="info">{tr("بوابة", "portal")}</Badge>}</> },
          { key: "stage", label: tr("المرحلة", "Stage"), render: (r: any) => <>{name(r.stage)} <span className="faint small">({r.stage.index + 1}/{r.stage.of})</span></> },
          { key: "status", label: tr("الحالة", "Status"), render: (r: any) => <StatusBadge status={r.status} /> },
          { key: "due", label: tr("الموعد", "Due"), sort: (r: any) => r.stage_due_at ?? "", render: (r: any) => r.stage_due_at ? <span style={{ color: r.overdue ? "var(--bad)" : undefined }}>{fmtDate(r.stage_due_at)}{r.escalation_level > 0 && <> <Badge tone="bad">L{r.escalation_level}</Badge></>}</span> : "–" }]} /></Loader>}
      </Card>
      {intake && <CounterIntake onClose={() => setIntake(false)} onDone={(id) => nav(`/cases/${id}`)} />}
    </>
  );
}

export function DynamicForm({ schema, value, onChange }: { schema: any[]; value: Record<string, any>; onChange: (v: Record<string, any>) => void }) {
  const { tr } = useI18n();
  const set = (k: string, v: any) => onChange({ ...value, [k]: v });
  return <div className="grid g2">{schema.map((f) => (
    <Field key={f.key} label={<>{tr(f.label_ar || f.key, f.label_en || f.key)}{f.required && " *"}</>}>
      {f.type === "select" ? <select className="input" value={value[f.key] ?? ""} onChange={(e) => set(f.key, e.target.value)}>
        <option value="">—</option>{(f.options || []).map((o: string) => <option key={o} value={o}>{o}</option>)}</select>
        : f.type === "boolean" ? <input type="checkbox" checked={!!value[f.key]} onChange={(e) => set(f.key, e.target.checked)} />
        : f.type === "textarea" ? <textarea className="input" rows={3} value={value[f.key] ?? ""} onChange={(e) => set(f.key, e.target.value)} />
        : <input className="input" type={f.type === "number" ? "number" : f.type === "date" ? "date" : "text"} value={value[f.key] ?? ""}
          onChange={(e) => set(f.key, f.type === "number" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value)} />}
    </Field>))}</div>;
}

function CounterIntake({ onClose, onDone }: { onClose: () => void; onDone: (id: number) => void }) {
  const { tr, name } = useI18n();
  const defs = useApi<any[]>("/api/workflow/definitions");
  const [defId, setDefId] = useState<number | null>(null);
  const [form, setForm] = useState<Record<string, any>>({});
  const [applicant, setApplicant] = useState("");
  const act = useAction();
  const d = defs.data?.find((x) => x.id === defId);
  return (
    <Modal title={tr("استقبال طلب من الكاونتر", "Counter intake")} onClose={onClose} footer={<button className="btn primary" disabled={!d || act.busy}
      onClick={() => act.run(async () => { const c = await api("/api/workflow/cases", { body: { definition_id: defId, applicant_name: applicant, form_data: form } }); onDone(c.id); })}>{tr("فتح المعاملة", "Open case")}</button>}>
      <div className="stack">
        <Field label={tr("الخدمة", "Service")}><select className="input" value={defId ?? ""} onChange={(e) => { setDefId(Number(e.target.value)); setForm({}); }}>
          <option value="">—</option>{(defs.data ?? []).filter((x) => x.status === "active").map((x) => <option key={x.id} value={x.id}>{name(x)}</option>)}</select></Field>
        <Field label={tr("اسم المتقدم", "Applicant name")}><input className="input" value={applicant} onChange={(e) => setApplicant(e.target.value)} /></Field>
        {d && <DynamicForm schema={d.form_schema} value={form} onChange={setForm} />}
        <ErrorNote error={act.error} />
      </div>
    </Modal>
  );
}

export function CaseDetail() {
  const { id } = useParams();
  const { tr, name, fmtDate, fmtMoney } = useI18n();
  const { byId } = useUnits();
  const c = useApi<any>(`/api/workflow/cases/${id}`);
  const [note, setNote] = useState("");
  const [kind, setKind] = useState("site_plan");
  const act = useAction();
  const d = c.data;
  const doAct = (action: string) => act.run(async () => { c.setData(await api(`/api/workflow/cases/${id}/act`, { body: { action, note: note || null } })); setNote(""); });
  return (
    <Loader state={c}>{d && <>
      <PageHeader title={<>{name(d.service)} <span className="num faint" style={{ fontSize: 15 }}>{d.ref}</span></>}
        sub={<span className="row"><StatusBadge status={d.status} /><span>{caseStatus(tr, d.status)}</span><span>{d.applicant_name}</span>{d.channel === "portal" && <Badge tone="info">{tr("بوابة المواطنين", "Citizen portal")}</Badge>}</span>} />
      <Card title={tr("المسار", "Route")}>
        <div className="stepper">{d.route.map((s: any, i: number) => (
          <div key={s.key} className={`step ${i < d.stage.index || d.status === "approved" ? "done" : i === d.stage.index ? "current" : ""}`}>
            <span className="step-n">{i < d.stage.index || d.status === "approved" ? <CheckCircle2 size={14} /> : i + 1}</span>{name(s)}</div>))}</div>
        <div className="row small muted" style={{ marginTop: 10 }}>
          <span>{tr("الجهة الحالية", "Current unit")}: <b>{name(byId.get(d.assigned_unit_id))}</b></span>
          {d.stage_due_at && <span style={{ color: d.overdue ? "var(--bad)" : undefined }}>{tr("الموعد", "Due")}: {fmtDate(d.stage_due_at)}</span>}
          {d.escalation_level > 0 && <Badge tone="bad">{tr("مستوى التصعيد", "Escalation")} {d.escalation_level}</Badge>}
        </div>
      </Card>
      <div className="grid g2">
        <Card title={tr("بيانات الطلب", "Application")}>
          <div className="kv">{d.form_schema.map((f: any) => <div key={f.key}><span>{tr(f.label_ar || f.key, f.label_en || f.key)}</span><b>{String(d.form_data[f.key] ?? "–")}</b></div>)}</div>
          <div className="kv" style={{ marginTop: 10 }}>{d.fee_lines.map((l: any, i: number) => <div key={i}><span>{tr(l.label_ar, l.label_en)}</span><b className="num">{fmtMoney(l.amount)}</b></div>)}
            <div><span>{tr("المدفوع / الإجمالي", "Paid / total")}</span><b className="num">{fmtMoney(d.fees_paid)} / {fmtMoney(d.fees_total)}</b></div></div>
        </Card>
        <Card title={tr("الإجراء", "Action")}>
          {d.allowed_actions.length ? <div className="stack">
            <textarea className="input" rows={3} placeholder={tr("ملاحظة (مطلوبة عند الإعادة أو الرفض)", "Note (required to return or reject)")} value={note} onChange={(e) => setNote(e.target.value)} />
            <div className="row">{d.allowed_actions.map((a: string) => <button key={a} disabled={act.busy} className={`btn ${a === "approve" ? "primary" : a === "reject" ? "danger" : ""}`} onClick={() => doAct(a)}>{tr(...ACTION_LABEL[a])}</button>)}</div>
          </div> : <div className="empty small">{d.status === "returned" ? tr("بانتظار تصحيح المتقدم", "Waiting for the applicant to correct") : tr("لا توجد إجراءات متاحة لك في هذه المرحلة (قد يكون بسبب فصل المهام).", "No action available to you at this stage (this can be separation of duties).")}</div>}
          <ErrorNote error={act.error} />
          <div className="row" style={{ marginTop: 12 }}>
            <select className="input" style={{ maxWidth: 160 }} value={kind} onChange={(e) => setKind(e.target.value)}>
              {[...d.required_attachments.map((a: any) => a.kind), "other"].map((k: string) => <option key={k}>{k}</option>)}</select>
            <label className="btn sm"><FileUp size={15} />{tr("إرفاق ملف", "Attach file")}<input type="file" hidden accept=".pdf,image/png,image/jpeg"
              onChange={(e) => e.target.files?.[0] && act.run(async () => { await upload(`/api/workflow/cases/${id}/attachments`, e.target.files![0], { kind }); c.reload(); })} /></label>
          </div>
          <div className="list" style={{ marginTop: 8 }}>{d.attachments.map((a: any) => <a key={a.id} href={`/api/workflow/attachments/${a.id}`}><Badge><SV v={a.kind} /></Badge> {a.filename}</a>)}</div>
        </Card>
      </div>
      <Card title={tr("السجل", "History")}>
        <div className="timeline">{d.events.map((e: any, i: number) => <div key={i} className={e.internal ? "internal" : ""}>
          <b>{tr(...(ACTION_LABEL[e.action] ?? [e.action, e.action]))}</b> <span className="faint small">{fmtDate(e.at)}</span>
          {e.stage_key && <span className="small muted"> · {e.stage_key}{e.to_stage_key ? ` → ${e.to_stage_key}` : ""}</span>}
          {e.by_applicant && <Badge tone="info">{tr("المتقدم", "applicant")}</Badge>}{e.internal && <Badge>{tr("داخلي", "internal")}</Badge>}
          {e.note && <div className="small">{e.note}</div>}</div>)}</div>
      </Card>
    </>}</Loader>
  );
}

function AiAssist() {
  const { tr, name } = useI18n();
  const { units } = useUnits();
  const [text, setText] = useState("");
  const [res, setRes] = useState<any>(null);
  const [photo, setPhoto] = useState<any>(null);
  const [conf, setConf] = useState<any>({ unit_id: "", lat: 24.7, lng: 46.7, description: "" });
  const act = useAction();
  return <div className="grid g2">
    <div className="stack">
      <b>{tr("تصنيف طلب نصي", "Classify a text request")}</b>
      <textarea className="input" rows={4} value={text} onChange={(e) => setText(e.target.value)} placeholder={tr("مثال: حفرة كبيرة أمام المدرسة", "e.g. a big pothole in front of the school")} />
      <button className="btn" disabled={act.busy || text.length < 5} onClick={() => act.run(async () => setRes(await api("/api/analytics/classify-request", { body: { text } })))}><Sparkles size={15} />{tr("اقترح التصنيف", "Suggest")}</button>
      {res && <div className="notice"><div>{tr("الخدمة المقترحة", "Suggested service")}: <b>{res.output.type ? name(res.output.type) : "—"}</b></div>
        <div>{tr("الأولوية", "Priority")}: <b>{res.output.priority}</b> · {tr("الثقة", "confidence")} {Math.round(res.output.confidence * 100)}% · <span className="faint">{res.engine}</span></div>
        <div className="small faint">{res.output.reason}</div><div className="small">{tr("اقتراح فقط — القرار للموظف.", "Suggestion only — staff decide.")}</div></div>}
    </div>
    <div className="stack">
      <b>{tr("تحليل صورة مخالفة", "Analyse a violation photo")}</b>
      <div className="small muted">{tr("تُزال بيانات الصورة الوصفية (الموقع والجهاز) قبل إرسالها، ويُمنع النموذج من وصف الأشخاص.", "Metadata (location, device) is stripped before sending, and the model is told not to describe people.")}</div>
      <label className="btn"><Camera size={15} />{tr("اختر صورة", "Choose photo")}<input type="file" hidden accept="image/png,image/jpeg"
        onChange={(e) => e.target.files?.[0] && act.run(async () => { const r = await upload("/api/analytics/photo", e.target.files![0]); setPhoto(r); setConf({ ...conf, kind: r.output.kind, description: r.output.description }); })} /></label>
      {photo && <div className="notice stack">
        <div>{tr("النوع المقترح", "Suggested kind")}: <b>{photo.output.kind}</b> ({Math.round(photo.output.confidence * 100)}%) — {photo.output.description}</div>
        <div className="grid g2">
          <Field label={tr("النوع المؤكد", "Confirmed kind")}><input className="input" value={conf.kind} onChange={(e) => setConf({ ...conf, kind: e.target.value })} /></Field>
          <Field label={tr("الجهة", "Unit")}><select className="input" value={conf.unit_id} onChange={(e) => setConf({ ...conf, unit_id: Number(e.target.value) })}><option value="">—</option>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
        </div>
        <button className="btn primary" onClick={() => act.run(async () => { const r = await api(`/api/analytics/suggestions/${photo.id}/accept-violation`, { body: conf }); setPhoto(null); alertNote(r.ref); })}>{tr("تسجيل المخالفة بعد التحقق", "Record violation (verified)")}</button>
      </div>}
      <ErrorNote error={act.error} />
    </div>
  </div>;
}

function alertNote(ref: string) { console.info("violation recorded", ref); }

// ---------------------------------------------------------------- workflow designer
export function Workflows() {
  const { tr, name } = useI18n();
  const nav = useNavigate();
  const list = useApi<any[]>("/api/workflow/definitions", { include_retired: true });
  const [creating, setCreating] = useState(false);
  return <>
    <PageHeader title={tr("تصميم مسارات العمل", "Workflow designer")} sub={tr("أنشئ خدمة جديدة بمراحلها ومددها ورسومها دون برمجة. التعديل على مسار منشور يُنشئ إصداراً جديداً ولا يغير المعاملات الجارية.", "Build a service with its stages, deadlines and fees without code. Editing a published workflow creates a new version; running cases keep their rules.")}
      actions={<button className="btn primary" onClick={() => setCreating(true)}><Plus size={16} />{tr("مسار جديد", "New workflow")}</button>} />
    <Card><Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => nav(`/workflows/${r.id}`)} cols={[
      { key: "n", label: tr("الخدمة", "Service"), render: (r: any) => <b>{name(r)}</b> }, { key: "key", label: "key", render: (r: any) => <span className="num small">{r.key}</span> },
      { key: "v", label: tr("الإصدار", "Version"), render: (r: any) => `v${r.version}` }, { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "active" ? "ok" : r.status === "draft" ? "brand" : undefined}><SV v={r.status} /></Badge> },
      { key: "st", label: tr("المراحل", "Stages"), num: true, render: (r: any) => r.stages.length }, { key: "o", label: tr("معاملات مفتوحة", "Open cases"), num: true, render: (r: any) => r.open_cases }]} /></Loader></Card>
    {creating && <NewWorkflow onClose={() => setCreating(false)} onDone={(id) => nav(`/workflows/${id}`)} />}
  </>;
}

function NewWorkflow({ onClose, onDone }: { onClose: () => void; onDone: (id: number) => void }) {
  const { tr, name } = useI18n();
  const { units } = useUnits();
  const [b, setB] = useState<any>({ key: "", name_ar: "", name_en: "", category: "permit", owning_unit_id: "" });
  const act = useAction();
  return <Modal title={tr("مسار جديد", "New workflow")} onClose={onClose} footer={<button className="btn primary" disabled={act.busy}
    onClick={() => act.run(async () => { const r = await api("/api/workflow/definitions", { body: { ...b, owning_unit_id: Number(b.owning_unit_id) } }); onDone(r.id); })}>{tr("إنشاء", "Create")}</button>}>
    <div className="stack">
      <Field label="key (a-z, 0-9, _)"><input className="input" value={b.key} onChange={(e) => setB({ ...b, key: e.target.value })} /></Field>
      <div className="grid g2"><Field label={tr("الاسم بالعربية", "Arabic name")}><input className="input" value={b.name_ar} onChange={(e) => setB({ ...b, name_ar: e.target.value })} /></Field>
        <Field label={tr("الاسم بالإنجليزية", "English name")}><input className="input" value={b.name_en} onChange={(e) => setB({ ...b, name_en: e.target.value })} /></Field></div>
      <Field label={tr("الجهة المالكة", "Owning unit")}><select className="input" value={b.owning_unit_id} onChange={(e) => setB({ ...b, owning_unit_id: e.target.value })}><option value="">—</option>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
      <ErrorNote error={act.error} />
    </div></Modal>;
}

export function WorkflowEditor() {
  const { id } = useParams();
  const { tr, name } = useI18n();
  const { units } = useUnits();
  const nav = useNavigate();
  const d = useApi<any>(`/api/workflow/definitions/${id}`);
  const [draft, setDraft] = useState<any>(null);
  const act = useAction();
  const w = draft ?? d.data;
  const editable = d.data?.status === "draft";
  const up = (patch: any) => setDraft({ ...w, ...patch });
  const setList = (k: string, i: number, patch: any) => up({ [k]: w[k].map((x: any, j: number) => (j === i ? { ...x, ...patch } : x)) });
  const move = (k: string, i: number, dir: number) => { const a = [...w[k]]; const j = i + dir; if (j < 0 || j >= a.length) return; [a[i], a[j]] = [a[j], a[i]]; up({ [k]: a }); };
  const save = () => act.run(async () => { const body = { key: w.key, name_ar: w.name_ar, name_en: w.name_en, category: w.category, description: w.description, owning_unit_id: w.owning_unit_id, form_schema: w.form_schema, stages: w.stages, fee_rules: w.fee_rules, required_attachments: w.required_attachments, public: w.public };
    await api(`/api/workflow/definitions/${id}`, { method: "PUT", body }); setDraft(null); d.reload(); });
  return <Loader state={d}>{w && <>
    <PageHeader title={<>{name(w)} <Badge tone={w.status === "active" ? "ok" : "brand"}>v{w.version} · {w.status}</Badge></>}
      sub={w.versions?.length > 1 && <span className="row">{w.versions.map((v: any) => <a key={v.id} href={`/workflows/${v.id}`}>v{v.version} ({v.status})</a>)}</span>}
      actions={<div className="row">
        {editable && <button className="btn" disabled={!draft || act.busy} onClick={save}>{tr("حفظ", "Save")}</button>}
        {editable && <button className="btn primary" disabled={!!draft || act.busy} onClick={() => act.run(async () => { await api(`/api/workflow/definitions/${id}/publish`, { method: "POST" }); d.reload(); })}>{tr("نشر", "Publish")}</button>}
        {!editable && <button className="btn" onClick={() => act.run(async () => { const r = await api(`/api/workflow/definitions/${id}/new-version`, { method: "POST" }); nav(`/workflows/${r.id}`); })}>{tr("إصدار جديد للتعديل", "New version to edit")}</button>}
      </div>} />
    <ErrorNote error={act.error} />
    {d.data?.problems?.length > 0 && <div className="notice warn">{d.data.problems.map((p: string) => <div key={p}>• {p}</div>)}</div>}
    <Card title={tr("المراحل", "Stages")} actions={editable && <button className="btn sm" onClick={() => up({ stages: [...w.stages, { key: `stage_${w.stages.length + 1}`, name_ar: "", name_en: "", unit_id: w.owning_unit_id, sla_days: 3, actions: ["approve", "return", "reject"] }] })}><Plus size={14} />{tr("مرحلة", "Stage")}</button>}>
      <div className="stack">{w.stages.map((s: any, i: number) => (
        <div key={i} className="editor-row">
          <span className="step-n">{i + 1}</span>
          <input className="input" disabled={!editable} value={s.key} onChange={(e) => setList("stages", i, { key: e.target.value })} style={{ maxWidth: 120 }} />
          <input className="input" disabled={!editable} placeholder={tr("الاسم", "Name")} value={tr(s.name_ar ?? "", s.name_en ?? "")} onChange={(e) => setList("stages", i, tr("x", "y") === "x" ? { name_ar: e.target.value } : { name_en: e.target.value })} />
          <select className="input" disabled={!editable} value={s.unit_id} onChange={(e) => setList("stages", i, { unit_id: Number(e.target.value) })}>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select>
          <input className="input" disabled={!editable} type="number" min={1} value={s.sla_days} onChange={(e) => setList("stages", i, { sla_days: Number(e.target.value) })} style={{ maxWidth: 70 }} title={tr("المدة بالأيام", "SLA days")} />
          <label className="check small"><input type="checkbox" disabled={!editable} checked={!!s.distinct_actor} onChange={(e) => setList("stages", i, { distinct_actor: e.target.checked })} />{tr("موظف مختلف", "Different officer")}</label>
          <span className="small faint">{s.when ? `${tr("شرط", "if")} ${s.when.field} ${s.when.op} ${s.when.value}` : ""}</span>
          {editable && <span className="row"><button className="btn ghost sm" onClick={() => move("stages", i, -1)}><ArrowUp size={14} /></button><button className="btn ghost sm" onClick={() => move("stages", i, 1)}><ArrowDown size={14} /></button>
            <button className="btn ghost sm" onClick={() => up({ stages: w.stages.filter((_: any, j: number) => j !== i) })}><Trash2 size={14} /></button></span>}
        </div>))}</div>
    </Card>
    <div className="grid g2">
      <Card title={tr("حقول النموذج", "Form fields")} actions={editable && <button className="btn sm" onClick={() => up({ form_schema: [...w.form_schema, { key: `field_${w.form_schema.length + 1}`, type: "text", label_ar: "", label_en: "", required: false }] })}><Plus size={14} /></button>}>
        <div className="stack">{w.form_schema.map((f: any, i: number) => <div key={i} className="editor-row">
          <input className="input" disabled={!editable} value={f.key} onChange={(e) => setList("form_schema", i, { key: e.target.value })} style={{ maxWidth: 110 }} />
          <input className="input" disabled={!editable} value={tr(f.label_ar ?? "", f.label_en ?? "")} onChange={(e) => setList("form_schema", i, tr("x", "y") === "x" ? { label_ar: e.target.value } : { label_en: e.target.value })} />
          <select className="input" disabled={!editable} value={f.type} onChange={(e) => setList("form_schema", i, { type: e.target.value })} style={{ maxWidth: 110 }}>{["text", "textarea", "number", "date", "select", "boolean"].map((x) => <option key={x}>{x}</option>)}</select>
          <label className="check small"><input type="checkbox" disabled={!editable} checked={!!f.required} onChange={(e) => setList("form_schema", i, { required: e.target.checked })} />{tr("إلزامي", "Required")}</label>
          {editable && <button className="btn ghost sm" onClick={() => up({ form_schema: w.form_schema.filter((_: any, j: number) => j !== i) })}><Trash2 size={14} /></button>}
        </div>)}</div>
      </Card>
      <Card title={tr("الرسوم", "Fees")} actions={editable && <button className="btn sm" onClick={() => up({ fee_rules: [...w.fee_rules, { label_ar: "رسم", label_en: "Fee", amount: "0" }] })}><Plus size={14} /></button>}>
        <div className="stack">{w.fee_rules.map((r: any, i: number) => <div key={i} className="editor-row">
          <input className="input" disabled={!editable} value={tr(r.label_ar ?? "", r.label_en ?? "")} onChange={(e) => setList("fee_rules", i, tr("x", "y") === "x" ? { label_ar: e.target.value } : { label_en: e.target.value })} />
          <input className="input num" disabled={!editable} value={r.amount} onChange={(e) => setList("fee_rules", i, { amount: e.target.value })} style={{ maxWidth: 90 }} />
          <select className="input" disabled={!editable} value={r.per_field ?? ""} onChange={(e) => setList("fee_rules", i, { per_field: e.target.value || undefined })} style={{ maxWidth: 140 }}>
            <option value="">{tr("مبلغ ثابت", "fixed")}</option>{w.form_schema.filter((f: any) => f.type === "number").map((f: any) => <option key={f.key} value={f.key}>× {f.key}</option>)}</select>
          {editable && <button className="btn ghost sm" onClick={() => up({ fee_rules: w.fee_rules.filter((_: any, j: number) => j !== i) })}><Trash2 size={14} /></button>}
        </div>)}</div>
      </Card>
    </div>
  </>}</Loader>;
}
