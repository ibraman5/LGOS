// Citizen portal: a separate app on /portal with its own session (never shares the staff cookie).
import { useEffect, useMemo, useState } from "react";
import { NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { CalendarDays, FileUp, Landmark, LogOut, Scale, ShieldAlert } from "lucide-react";
import { api, describeError, upload } from "../api";
import { useI18n } from "../i18n";
import { SV } from "../labels";
import { MapView, type LayerData } from "../MapView";
import { Badge, Card, ErrorNote, Field, Loader, Modal, PageHeader, useAction, useApi } from "../ui";
import { DynamicForm, caseStatus } from "./Cases";

type Citizen = { id: number; email: string; full_name: string };

function usePortalInfo() { return useApi<any>("/api/portal/info"); }

export default function Portal() {
  const { tr, name, locale, setLocale } = useI18n();
  const info = usePortalInfo();
  const [me, setMe] = useState<Citizen | null | undefined>(undefined);
  const load = () => api<any>("/api/portal/me").then((r) => setMe(r.citizen)).catch(() => setMe(null));
  useEffect(() => { load(); }, []);
  const logout = async () => { try { await api("/api/portal/logout", { method: "POST" }); } finally { setMe(null); } };
  const gov = info.data?.government;
  return (
    <div className="portal">
      {gov?.is_demo && <div className="demo-banner">⚑ {tr("بوابة تجريبية لحكومة وهمية — لا تُدخل بيانات حقيقية", "Demo portal for a fictional government — do not enter real data")}</div>}
      <div className="portal-top">
        <a href="/portal" className="row" style={{ fontWeight: 600 }}><Landmark size={20} />{gov ? name(gov) : "…"} · {tr("خدمات المواطنين", "Citizen services")}</a>
        <div className="row">
          <button className="btn sm" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>{locale === "ar" ? "English" : "العربية"}</button>
          {me && <><span className="small">{me.full_name}</span><button className="btn sm" onClick={logout}><LogOut size={15} /></button></>}
        </div>
      </div>
      <nav className="portal-nav">
        <NavLink to="/portal" end>{tr("الخدمات", "Services")}</NavLink>
        {me && <><NavLink to="/portal/cases">{tr("طلباتي", "My applications")}</NavLink><NavLink to="/portal/requests">{tr("بلاغاتي", "My reports")}</NavLink>
          <NavLink to="/portal/violations">{tr("مخالفاتي", "My fines")}</NavLink><NavLink to="/portal/appointments">{tr("مواعيدي", "Appointments")}</NavLink></>}
        <NavLink to="/portal/regulations">{tr("اللوائح", "By-laws")}</NavLink>
        <NavLink to="/portal/integrity">{tr("بلاغ نزاهة", "Integrity report")}</NavLink>
      </nav>
      <div className="portal-body">
        <Loader state={info}>{info.data && me !== undefined && (
          <Routes>
            <Route index element={<Home info={info.data} me={me} onAuth={load} />} />
            <Route path="apply/:id" element={me ? <Apply info={info.data} /> : <Auth onAuth={load} />} />
            <Route path="report/:id" element={me ? <FileRequest info={info.data} /> : <Auth onAuth={load} />} />
            <Route path="cases" element={me ? <MyCases /> : <Auth onAuth={load} />} />
            <Route path="cases/:id" element={me ? <MyCase /> : <Auth onAuth={load} />} />
            <Route path="requests" element={me ? <MyRequests /> : <Auth onAuth={load} />} />
            <Route path="violations" element={me ? <MyViolations info={info.data} /> : <Auth onAuth={load} />} />
            <Route path="appointments" element={me ? <Appointments /> : <Auth onAuth={load} />} />
            <Route path="regulations" element={<Regulations />} />
            <Route path="integrity" element={<Integrity />} />
            <Route path="login" element={<Auth onAuth={load} />} />
          </Routes>)}</Loader>
      </div>
    </div>
  );
}

function Home({ info, me, onAuth }: { info: any; me: Citizen | null; onAuth: () => void }) {
  const { tr, name, fmtMoney } = useI18n();
  const nav = useNavigate();
  return <>
    {!me && <Auth onAuth={onAuth} compact />}
    <PageHeader title={tr("التراخيص والتصاريح", "Licences & permits")} sub={tr("قدّم طلبك وارفق المستندات وادفع الرسوم وتابع كل مرحلة.", "Apply, attach documents, pay fees and follow every stage.")} />
    <div className="grid g3">{info.applications.map((a: any) => (
      <button key={a.id} className="svc-card" onClick={() => nav(`/portal/apply/${a.id}`)}>
        <b>{name(a)}</b><span className="small muted">{a.stages} {tr("مراحل", "stages")} · ~{a.sla_days} {tr("يوم", "days")}</span>
        <span className="small">{a.fee_rules.length ? `${tr("رسوم من", "Fees from")} ${fmtMoney(a.fee_rules[0].amount)}` : tr("بدون رسوم", "No fee")}</span>
      </button>))}</div>
    <PageHeader title={tr("البلاغات والشكاوى", "Reports & complaints")} />
    <div className="grid g4">{info.request_types.map((t: any) => (
      <button key={t.id} className="svc-card" onClick={() => nav(`/portal/report/${t.id}`)}><b>{name(t)}</b><span className="small muted">{tr("مدة المعالجة", "Handled within")} {t.sla_days} {tr("يوم", "days")}</span></button>))}</div>
  </>;
}

function Auth({ onAuth, compact }: { onAuth: () => void; compact?: boolean }) {
  const { tr } = useI18n();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState<any>({ email: "", password: "", full_name: "", phone: "" });
  const act = useAction();
  const submit = () => act.run(async () => {
    await api(`/api/portal/${mode}`, { body: mode === "login" ? { email: f.email, password: f.password } : f });
    onAuth();
  });
  return <Card title={mode === "login" ? tr("تسجيل الدخول", "Sign in") : tr("حساب جديد", "Create account")}>
    <div className={compact ? "grid g4" : "stack"} style={{ alignItems: "end" }}>
      {mode === "register" && <Field label={tr("الاسم الكامل", "Full name")}><input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>}
      <Field label={tr("البريد الإلكتروني", "Email")}><input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
      <Field label={tr("كلمة المرور", "Password")}><input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} onKeyDown={(e) => e.key === "Enter" && submit()} /></Field>
      <div className="row"><button className="btn primary" disabled={act.busy} onClick={submit}>{mode === "login" ? tr("دخول", "Sign in") : tr("إنشاء", "Create")}</button>
        <button className="btn ghost sm" onClick={() => setMode(mode === "login" ? "register" : "login")}>{mode === "login" ? tr("حساب جديد", "New account") : tr("لدي حساب", "I have an account")}</button></div>
    </div>
    {compact && <div className="small faint" style={{ marginTop: 6 }}>{tr("تجريبي: citizen1@demo.example / Demo#Valley2026", "Demo: citizen1@demo.example / Demo#Valley2026")}</div>}
    <ErrorNote error={act.error} />
  </Card>;
}

function PickMap({ info, value, onPick }: { info: any; value: [number, number] | null; onPick: (p: [number, number]) => void }) {
  const layers: LayerData[] = useMemo(() => value ? [{ key: "pick", data: { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [value[1], value[0]] } }] } as any,
    style: () => ({ color: "#b3261e", radius: 8 }), popup: () => "" }] : [], [value]);
  return <div className="map-pick"><MapView layers={layers} picking tiles={info.map} focus={value ?? [24.7136, 46.6753]} onMapClick={(lat, lng) => onPick([lat, lng])} /></div>;
}

function Apply({ info }: { info: any }) {
  const { id } = useParams();
  const { tr, name } = useI18n();
  const nav = useNavigate();
  const d = info.applications.find((a: any) => String(a.id) === id);
  const [form, setForm] = useState<Record<string, any>>({});
  const [pt, setPt] = useState<[number, number] | null>(null);
  const act = useAction();
  if (!d) return <div className="empty">—</div>;
  return <Card title={name(d)}>
    <div className="stack">
      <DynamicForm schema={d.form_schema} value={form} onChange={setForm} />
      <Field label={tr("الموقع (انقر على الخريطة)", "Location (click the map)")}><PickMap info={info} value={pt} onPick={setPt} /></Field>
      {d.required_attachments.length > 0 && <div className="small muted">{tr("ستُطلب منك المستندات بعد التقديم:", "You will attach documents after submitting:")} {d.required_attachments.map((a: any) => tr(a.label_ar, a.label_en)).join("، ")}</div>}
      <button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { const c = await api("/api/portal/cases", { body: { definition_id: d.id, form_data: form, lat: pt?.[0], lng: pt?.[1] } }); nav(`/portal/cases/${c.id}`); })}>{tr("تقديم الطلب", "Submit application")}</button>
      <ErrorNote error={act.error} />
    </div>
  </Card>;
}

function MyCases() {
  const { tr, name, fmtDate } = useI18n();
  const nav = useNavigate();
  const list = useApi<any[]>("/api/portal/cases");
  return <Card title={tr("طلباتي", "My applications")}><Loader state={list}>{list.data?.length ? <div className="list">{list.data.map((c) => (
    <a key={c.id} className="row spread" onClick={() => nav(`/portal/cases/${c.id}`)} style={{ cursor: "pointer", color: "inherit" }}>
      <span><b>{name(c.service)}</b> <span className="num small faint">{c.ref}</span></span>
      <span className="row"><Badge tone={c.status === "approved" ? "ok" : c.status === "returned" ? "warn" : c.status === "rejected" ? "bad" : "info"}>{caseStatus(tr, c.status)}</Badge><span className="small faint">{fmtDate(c.submitted_at)}</span></span>
    </a>))}</div> : <div className="empty">{tr("لا توجد طلبات بعد", "No applications yet")}</div>}</Loader></Card>;
}

function MyCase() {
  const { id } = useParams();
  const { tr, name, fmtDate, fmtMoney } = useI18n();
  const c = useApi<any>(`/api/portal/cases/${id}`);
  const [kind, setKind] = useState("");
  const [form, setForm] = useState<Record<string, any> | null>(null);
  const [receipt, setReceipt] = useState<any>(null);
  const act = useAction();
  const d = c.data;
  const due = d ? Number(d.fees_total) - Number(d.fees_paid) : 0;
  return <Loader state={c}>{d && <>
    <PageHeader title={<>{name(d.service)} <span className="num faint" style={{ fontSize: 15 }}>{d.ref}</span></>} sub={caseStatus(tr, d.status)} />
    {d.status === "returned" && <div className="notice warn">{tr("أُعيد طلبك للتصحيح:", "Your application was returned for correction:")} {[...d.events].reverse().find((e: any) => e.action === "return")?.note}</div>}
    <Card title={tr("مراحل الطلب", "Progress")}>
      <div className="stepper">{d.route.map((s: any, i: number) => <div key={s.key} className={`step ${i < d.stage.index || d.status === "approved" ? "done" : i === d.stage.index ? "current" : ""}`}><span className="step-n">{i + 1}</span>{name(s)}</div>)}</div>
      {d.stage_due_at && <div className="small muted" style={{ marginTop: 8 }}>{tr("الموعد المتوقع لإنهاء المرحلة", "Expected by")}: {fmtDate(d.stage_due_at)}</div>}
    </Card>
    <div className="grid g2">
      <Card title={tr("الرسوم", "Fees")}>
        <div className="kv">{d.fee_lines.map((l: any, i: number) => <div key={i}><span>{tr(l.label_ar, l.label_en)}</span><b>{fmtMoney(l.amount)}</b></div>)}
          <div><span>{tr("المتبقي", "Outstanding")}</span><b>{fmtMoney(due)}</b></div></div>
        {due > 0 && !["rejected", "cancelled"].includes(d.status) && <button className="btn primary" style={{ marginTop: 10 }} disabled={act.busy}
          onClick={() => act.run(async () => { const r = await api(`/api/portal/cases/${id}/pay`, { method: "POST" }); setReceipt(r.payment); c.setData(r.case); })}>{tr("ادفع الآن", "Pay now")}</button>}
        {d.payments.map((p: any) => <div key={p.ref} className="small">✓ {p.ref} · {fmtMoney(p.amount)} · {tr("إيصال", "receipt")} {p.receipt_no}</div>)}
      </Card>
      <Card title={tr("المستندات", "Documents")}>
        <div className="row">
          <select value={kind} onChange={(e) => setKind(e.target.value)} style={{ maxWidth: 180 }}><option value="">{tr("نوع المستند", "Document type")}</option>
            {d.required_attachments.map((a: any) => <option key={a.kind} value={a.kind}>{tr(a.label_ar, a.label_en)}</option>)}<option value="other">{tr("أخرى", "Other")}</option></select>
          <label className="btn sm"><FileUp size={15} />{tr("رفع", "Upload")}<input type="file" hidden accept=".pdf,image/png,image/jpeg" onChange={(e) => e.target.files?.[0] && act.run(async () => { await upload(`/api/portal/cases/${id}/attachments`, e.target.files![0], { kind: kind || "other" }); c.reload(); })} /></label>
        </div>
        <div className="list">{d.attachments.map((a: any) => <a key={a.id} href={`/api/portal/attachments/${a.id}`}><Badge><SV v={a.kind} /></Badge> {a.filename}</a>)}</div>
        {d.status === "returned" && <div className="stack" style={{ marginTop: 10 }}>
          {form ? <DynamicForm schema={d.form_schema} value={form} onChange={setForm} /> : <button className="btn sm" onClick={() => setForm({ ...d.form_data })}>{tr("تعديل البيانات", "Edit details")}</button>}
          <button className="btn primary" onClick={() => act.run(async () => c.setData(await api(`/api/portal/cases/${id}/resubmit`, { body: { form_data: form } })))}>{tr("إعادة التقديم", "Resubmit")}</button>
        </div>}
      </Card>
    </div>
    <ErrorNote error={act.error} />
    <Card title={tr("السجل", "History")}><div className="timeline">{d.events.map((e: any, i: number) => <div key={i}><b>{caseEventLabel(tr, e.action)}</b> <span className="small faint">{fmtDate(e.at)}</span>{e.note && <div className="small">{e.note}</div>}</div>)}</div></Card>
    {receipt && <Modal title={tr("إيصال الدفع", "Payment receipt")} onClose={() => setReceipt(null)}><div className="kv">
      <div><span>{tr("المرجع", "Reference")}</span><b>{receipt.ref}</b></div><div><span>{tr("رقم الإيصال", "Receipt")}</span><b>{receipt.receipt_no}</b></div>
      <div><span>{tr("المبلغ", "Amount")}</span><b>{fmtMoney(receipt.amount)}</b></div></div>
      {receipt.provider === "simulated" && <div className="notice warn">{tr("دفع تجريبي — لم تُحوَّل أي أموال.", "Simulated payment — no money was moved.")}</div>}</Modal>}
  </>}</Loader>;
}

function caseEventLabel(tr: (a: string, e: string) => string, a: string) {
  const m: Record<string, [string, string]> = { submit: ["تم التقديم", "Submitted"], approve: ["اعتماد مرحلة", "Stage approved"], return: ["أعيد للتصحيح", "Returned for correction"],
    reject: ["رُفض", "Rejected"], resubmit: ["أعيد التقديم", "Resubmitted"], pay: ["دفع الرسوم", "Fees paid"], cancel: ["سُحب", "Withdrawn"] };
  return m[a] ? tr(...m[a]) : a;
}

function FileRequest({ info }: { info: any }) {
  const { id } = useParams();
  const { tr, name } = useI18n();
  const nav = useNavigate();
  const t = info.request_types.find((x: any) => String(x.id) === id);
  const [text, setText] = useState("");
  const [pt, setPt] = useState<[number, number] | null>(null);
  const [sug, setSug] = useState<any>(null);
  const act = useAction();
  return <Card title={t ? name(t) : ""}>
    <div className="stack">
      <Field label={tr("صف المشكلة", "Describe the problem")}><textarea value={text} onChange={(e) => setText(e.target.value)} onBlur={() => text.length > 10 && info.modules.includes("analytics") && api("/api/portal/classify", { body: { text } }).then(setSug).catch(() => null)} /></Field>
      {sug?.type && sug.type.id !== t?.id && <div className="notice small">{tr("يبدو أن هذا البلاغ يخص:", "This looks like:")} <b>{name(sug.type)}</b> — <a href={`/portal/report/${sug.type.id}`}>{tr("انتقل إليه", "switch")}</a></div>}
      <Field label={tr("الموقع", "Location")}><PickMap info={info} value={pt} onPick={setPt} /></Field>
      <button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { await api("/api/portal/requests", { body: { type_id: t.id, description: text, lat: pt?.[0], lng: pt?.[1] } }); nav("/portal/requests"); })}>{tr("إرسال", "Send")}</button>
      <ErrorNote error={act.error} />
    </div>
  </Card>;
}

function MyRequests() {
  const { tr, name, fmtDate } = useI18n();
  const list = useApi<any[]>("/api/portal/requests");
  const act = useAction();
  return <Card title={tr("بلاغاتي", "My reports")}><Loader state={list}>{list.data?.length ? <div className="list">{list.data.map((r) => (
    <div key={r.id} className="row spread"><span><b>{name(r.type)}</b> <span className="num small faint">{r.ref}</span><div className="small muted">{r.description}</div></span>
      <span className="row"><Badge tone={r.status === "closed" ? "ok" : "info"}><SV v={r.status} /></Badge><span className="small faint">{fmtDate(r.created_at)}</span>
        {r.status === "closed" && !r.satisfaction && [1, 2, 3, 4, 5].map((n) => <button key={n} className="btn ghost sm" onClick={() => act.run(async () => { await api(`/api/portal/requests/${r.id}/rate`, { body: { satisfaction: n } }); list.reload(); })}>{"★".repeat(n)}</button>)}
        {r.satisfaction && <span>{"★".repeat(r.satisfaction)}</span>}</span></div>))}</div> : <div className="empty">—</div>}</Loader></Card>;
}

function MyViolations({ info }: { info: any }) {
  const { tr, fmtMoney, fmtDate } = useI18n();
  const list = useApi<any[]>("/api/portal/violations");
  const [appeal, setAppeal] = useState<any>(null);
  const [grounds, setGrounds] = useState("");
  const act = useAction();
  const status = (v: any) => v.appeal_status === "pending" ? tr("قيد الاعتراض أمام المحكمة — التحصيل موقوف", "Under appeal in court — collection suspended")
    : v.appeal_status === "cancelled" ? tr("ألغتها المحكمة", "Cancelled by the court") : v.fine_paid ? tr("مدفوعة", "Paid") : tr("مستحقة", "Due");
  return <Card title={tr("مخالفاتي", "My fines")}><Loader state={list}>{list.data?.length ? <div className="list">{list.data.map((v) => (
    <div key={v.id} className="row spread"><span><b>{v.kind}</b> <span className="num small faint">{v.ref}</span><div className="small muted">{v.description} · {fmtDate(v.created_at)}</div></span>
      <span className="row"><b>{fmtMoney(v.fine_amount)}</b><Badge tone={v.fine_paid ? "ok" : v.appeal_status === "pending" ? "info" : "warn"}>{status(v)}</Badge>
        {!v.fine_paid && v.appeal_status === "none" && <><button className="btn sm primary" onClick={() => act.run(async () => { await api(`/api/portal/violations/${v.id}/pay`, { method: "POST" }); list.reload(); })}>{tr("دفع", "Pay")}</button>
          {info.modules.includes("judiciary") && <button className="btn sm" onClick={() => setAppeal(v)}><Scale size={14} />{tr("اعتراض", "Appeal")}</button>}</>}</span></div>))}</div> : <div className="empty">{tr("لا توجد مخالفات", "No fines")}</div>}</Loader>
    <ErrorNote error={act.error} />
    {appeal && <Modal title={tr("اعتراض أمام المحكمة", "Appeal to the court")} onClose={() => setAppeal(null)} footer={<button className="btn primary" disabled={grounds.length < 20}
      onClick={() => act.run(async () => { await api(`/api/portal/violations/${appeal.id}/appeal`, { body: { grounds } }); setAppeal(null); list.reload(); })}>{tr("تقديم الاعتراض", "File appeal")}</button>}>
      <div className="small muted">{tr("يُرفع الاعتراض إلى المحكمة المحلية المستقلة، ويوقف التحصيل حتى صدور الحكم.", "The appeal goes to the independent local court and suspends collection until judgment.")}</div>
      <textarea value={grounds} onChange={(e) => setGrounds(e.target.value)} placeholder={tr("أسباب الاعتراض (20 حرفاً على الأقل)", "Grounds (at least 20 characters)")} /></Modal>}
  </Card>;
}

function Appointments() {
  const { tr, name, fmtDate } = useI18n();
  const slots = useApi<any[]>("/api/portal/slots");
  const mine = useApi<any[]>("/api/portal/appointments");
  const act = useAction();
  const time = (s: string) => new Date(s).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return <div className="grid g2">
    <Card title={tr("حجز موعد", "Book an appointment")} icon={<CalendarDays size={16} />}><Loader state={slots}><div className="list">{(slots.data ?? []).slice(0, 24).map((s) => (
      <div key={s.id} className="row spread"><span>{tr(s.label_ar, s.label_en)} · {fmtDate(s.starts_at)} {time(s.starts_at)}</span>
        <button className="btn sm" disabled={act.busy} onClick={() => act.run(async () => { await api("/api/portal/appointments", { body: { slot_id: s.id } }); mine.reload(); slots.reload(); })}>{tr("احجز", "Book")} ({s.free})</button></div>))}</div></Loader></Card>
    <Card title={tr("مواعيدي", "My appointments")}><Loader state={mine}><div className="list">{(mine.data ?? []).map((a) => (
      <div key={a.id} className="row spread"><span>{name({ name_ar: a.label_ar, name_en: a.label_en })} · {fmtDate(a.starts_at)} {time(a.starts_at)} <span className="num small faint">{a.ref}</span></span>
        <span className="row"><Badge tone={a.status === "booked" ? "info" : undefined}><SV v={a.status} /></Badge>{a.status === "booked" && <button className="btn ghost sm" onClick={() => act.run(async () => { await api(`/api/portal/appointments/${a.id}/cancel`, { method: "POST" }); mine.reload(); slots.reload(); })}>{tr("إلغاء", "Cancel")}</button>}</span></div>))}</div></Loader>
      <ErrorNote error={act.error} /></Card>
  </div>;
}

function Regulations() {
  const { tr, fmtDate } = useI18n();
  const list = useApi<any[]>("/api/public/regulations");
  const [open, setOpen] = useState<any>(null);
  return <Card title={tr("اللوائح المحلية النافذة", "Local by-laws in force")}><Loader state={list}><div className="list">{(list.data ?? []).map((r) => (
    <a key={r.id} onClick={() => setOpen(r)} style={{ cursor: "pointer", color: "inherit" }}><b>{tr(r.title_ar, r.title_en)}</b> <span className="num small faint">{r.ref} · {fmtDate(r.enacted_on)}</span></a>))}</div></Loader>
    {open && <Modal title={tr(open.title_ar, open.title_en)} onClose={() => setOpen(null)}><div style={{ whiteSpace: "pre-wrap" }}>{open.body}</div></Modal>}</Card>;
}

function Integrity() {
  const { tr } = useI18n();
  const [f, setF] = useState<any>({ category: "bribery", description: "" });
  const [done, setDone] = useState<any>(null);
  const [code, setCode] = useState("");
  const [track, setTrack] = useState<any>(null);
  const act = useAction();
  const cats: [string, string, string][] = [["bribery", "رشوة", "Bribery"], ["misuse_of_funds", "إساءة استخدام المال العام", "Misuse of funds"], ["conflict_of_interest", "تضارب مصالح", "Conflict of interest"],
    ["abuse_of_power", "استغلال السلطة", "Abuse of power"], ["fraud", "احتيال", "Fraud"], ["other", "أخرى", "Other"]];
  return <div className="grid g2">
    <Card title={tr("بلاغ نزاهة سري", "Confidential integrity report")} icon={<ShieldAlert size={16} />}>
      <div className="stack">
        <div className="small muted">{tr("لا تحتاج إلى حساب. لا نحفظ عنوانك أو هويتك. يصل البلاغ إلى هيئة الرقابة المستقلة فقط.", "No account needed. We do not store your address or identity. Only the independent oversight body sees it.")}</div>
        <select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{cats.map(([k, a, e]) => <option key={k} value={k}>{tr(a, e)}</option>)}</select>
        <textarea rows={6} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} placeholder={tr("ماذا حدث؟ أين ومتى؟ (30 حرفاً على الأقل)", "What happened, where and when? (30+ characters)")} />
        <button className="btn primary" disabled={act.busy || f.description.length < 30} onClick={() => act.run(async () => setDone(await api("/api/public/integrity", { body: f })))}>{tr("إرسال", "Submit")}</button>
        {done && <div className="notice ok">{tr("احفظ رمز المتابعة — لا يمكن استعادته:", "Keep this tracking code — it cannot be recovered:")} <b className="num">{done.tracking_code}</b></div>}
      </div>
    </Card>
    <Card title={tr("متابعة بلاغ", "Follow a report")}>
      <div className="row"><input value={code} onChange={(e) => setCode(e.target.value)} placeholder="DEMO-TRACK-2026" /><button className="btn" onClick={() => api(`/api/public/integrity/${encodeURIComponent(code)}`).then(setTrack).catch((e) => setTrack({ error: describeError(e) }))}>{tr("تحقق", "Check")}</button></div>
      {track && (track.error ? <div className="notice bad">{track.error}</div> : <div className="kv" style={{ marginTop: 10 }}><div><span>{tr("المرجع", "Ref")}</span><b>{track.ref}</b></div><div><span>{tr("الحالة", "Status")}</span><b>{track.status}</b></div>{track.public_note && <div><span>{tr("ملاحظة", "Note")}</span><b>{track.public_note}</b></div>}</div>)}
      <ErrorNote error={act.error} />
    </Card>
  </div>;
}
