import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Gavel, ShieldCheck } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { BarChart } from "../charts";
import { useI18n } from "../i18n";
import { SV } from "../labels";
import { MapView, type LayerData } from "../MapView";
import { Badge, Card, ErrorNote, Field, Kpi, Loader, Modal, PageHeader, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

// ---------------------------------------------------------------- companies
export function Companies() {
  const { tr, name, fmtMoney, fmtNum } = useI18n();
  const { can, me } = useAuth();
  const isGovernor = me?.grants.some((g) => g.role === "governor" && !g.delegated) ?? false;
  const list = useApi<any[]>("/api/companies");
  const ev = useApi<any[]>("/api/companies/ownership-events");
  const flags = useApi<any[]>("/api/companies/integrity/flags");
  const [f, setF] = useState<any>(null);
  const act = useAction();
  const byId = new Map((list.data ?? []).map((c) => [c.id, c]));
  const KIND: Record<string, [string, string]> = { privatization: ["خصخصة", "Privatization"], renationalization: ["إعادة تأميم", "Renationalization"], capital_change: ["تغيير رأس المال", "Capital change"], merger: ["اندماج", "Merger"] };
  return <>
    <PageHeader title={tr("الشركات والاستثمار", "Companies & investment")} sub={tr("يعتمد المحافظ تغييرات الملكية بعد مراجعة تضارب المصالح، ثم تُحفظ في الذاكرة المؤسسية عند التنفيذ.", "The Governor approves ownership changes after conflict-of-interest checks; executed changes are recorded in institutional memory.")}
      actions={can("companies.ownership.propose") && <button className="btn primary" onClick={() => setF({ kind: "privatization" })}>{tr("اقتراح تغيير ملكية", "Propose ownership change")}</button>} />
    <Card><Loader state={list}><Table rows={list.data ?? []} cols={[{ key: "n", label: tr("الشركة", "Company"), render: (r: any) => <b>{name(r)}</b> }, { key: "rel", label: tr("العلاقة", "Relationship"), render: (r: any) => <Badge>{r.relationship}</Badge> },
      { key: "own", label: tr("حصة الحكومة", "Gov. share"), num: true, render: (r: any) => `${fmtNum(r.ownership_pct)}%` }, { key: "cap", label: tr("رأس المال", "Capital"), num: true, render: (r: any) => fmtMoney(r.capital) },
      { key: "p", label: tr("آخر ربح", "Last profit"), num: true, render: (r: any) => { const l = r.financials.at(-1); return l ? <span style={{ color: Number(l.profit) < 0 ? "var(--bad)" : undefined }}>{fmtMoney(l.profit)}</span> : "–"; } },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "active" ? "ok" : undefined}><SV v={r.status} /></Badge> }]} /></Loader></Card>
    <ErrorNote error={act.error} />
    <Card title={tr("تغييرات الملكية", "Ownership changes")}><Loader state={ev}><Table rows={ev.data ?? []} cols={[{ key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> },
      { key: "c", label: tr("الشركة", "Company"), render: (r: any) => name(byId.get(r.company_id)) }, { key: "k", label: tr("النوع", "Kind"), render: (r: any) => tr(...(KIND[r.kind] ?? [r.kind, r.kind])) },
      { key: "sh", label: tr("الحصة", "Share"), render: (r: any) => `${fmtNum(r.share_before)}% → ${fmtNum(r.share_after)}%` }, { key: "pr", label: tr("العائد", "Proceeds"), num: true, render: (r: any) => fmtMoney(r.proceeds) },
      { key: "st", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "executed" ? "ok" : r.status === "proposed" ? "warn" : "info"}><SV v={r.status} /></Badge> },
      { key: "x", label: "", render: (r: any) => <span className="row">
        {r.status === "proposed" && can("companies.ownership.approve") && isGovernor && <button className="btn sm primary" onClick={() => act.run(async () => { await api(`/api/companies/ownership-events/${r.id}/decide`, { body: { approve: true, note: "Approved after review of valuation" } }); ev.reload(); })}>{tr("اعتماد", "Approve")}</button>}
        {r.status === "approved" && <button className="btn sm" onClick={() => act.run(async () => { await api(`/api/companies/ownership-events/${r.id}/execute`, { method: "POST" }); ev.reload(); list.reload(); })}>{tr("تنفيذ", "Execute")}</button>}
        {r.decision_id && <a href={`/memory?decision=${r.decision_id}`}>{tr("القرار", "Decision")}</a>}</span> }]} /></Loader></Card>
    <Card title={tr("مؤشرات تضارب المصالح", "Conflict-of-interest flags")} icon={<ShieldCheck size={16} />}><Loader state={flags}>{flags.data?.length ? <div className="list">{flags.data.map((x: any, i: number) => <div key={i}><b>{x.company}</b> · {x.board_member}: <span className="muted">{x.detail}</span></div>)}</div> : <div className="empty">{tr("لا توجد مؤشرات", "No flags")}</div>}</Loader></Card>
    {f && <Modal title={tr("اقتراح تغيير ملكية", "Propose ownership change")} onClose={() => setF(null)} footer={<button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { await api("/api/companies/ownership-events", { body: { ...f, company_id: Number(f.company_id), target_company_id: f.target_company_id ? Number(f.target_company_id) : null } }); setF(null); ev.reload(); })}>{tr("رفع للاعتماد", "Submit for approval")}</button>}>
      <div className="grid g2"><Field label={tr("الشركة", "Company")}><select value={f.company_id ?? ""} onChange={(e) => setF({ ...f, company_id: e.target.value })}><option value="">—</option>{(list.data ?? []).map((c) => <option key={c.id} value={c.id}>{name(c)}</option>)}</select></Field>
        <Field label={tr("النوع", "Kind")}><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{tr(...v)}</option>)}</select></Field>
        <Field label={tr("الحصة بعد التغيير %", "Share after %")}><input value={f.share_after ?? ""} onChange={(e) => setF({ ...f, share_after: e.target.value })} /></Field>
        <Field label={tr("العائد/التكلفة", "Proceeds")}><input value={f.proceeds ?? ""} onChange={(e) => setF({ ...f, proceeds: e.target.value || 0 })} /></Field>
        {f.kind === "merger" && <Field label={tr("الشركة الدامجة", "Absorbing company")}><select value={f.target_company_id ?? ""} onChange={(e) => setF({ ...f, target_company_id: e.target.value })}><option value="">—</option>{(list.data ?? []).map((c) => <option key={c.id} value={c.id}>{name(c)}</option>)}</select></Field>}</div>
      <textarea placeholder={tr("المبررات (20 حرفاً على الأقل)", "Rationale (20+ characters)")} value={f.rationale ?? ""} onChange={(e) => setF({ ...f, rationale: e.target.value })} /><ErrorNote error={act.error} /></Modal>}
  </>;
}

// ---------------------------------------------------------------- oversight
export function Oversight() {
  const { tr, name, fmtDate } = useI18n();
  const { can } = useAuth();
  const { byId, units } = useUnits();
  const [sp] = useSearchParams();
  const [tab, setTab] = useState("findings");
  const list = useApi<any[]>("/api/oversight/findings");
  const [open, setOpen] = useState<number | null>(sp.get("finding") ? Number(sp.get("finding")) : null);
  const [nf, setNf] = useState<any>(null);
  const reports = useApi<any[]>(tab === "integrity" ? "/api/oversight/integrity-reports" : null);
  const decl = useApi<any[]>(tab === "declarations" ? "/api/oversight/declarations" : null);
  const act = useAction();
  const sev = (n: number) => <Badge tone={n >= 4 ? "bad" : n === 3 ? "warn" : undefined}>{["", tr("منخفضة", "low"), tr("متوسطة", "medium"), tr("عالية", "high"), tr("حرجة", "critical")][n]}</Badge>;
  return <>
    <PageHeader title={tr("الرقابة والنزاهة", "Oversight & integrity")} sub={tr("تفتح الهيئة الرقابية الملاحظات وتغلقها وحدها؛ ترد الجهة التنفيذية ولا تستطيع الإغلاق. بلاغات النزاهة لا تراها إلا الهيئة.", "Only the oversight body opens and closes findings; the audited body responds but cannot close. Integrity reports are visible to the oversight body only.")}
      actions={can("oversight.manage") && <button className="btn primary" onClick={() => setNf({ severity: 2 })}>{tr("ملاحظة جديدة", "New finding")}</button>} />
    <Tabs value={tab} onChange={setTab} items={[["findings", tr("الملاحظات", "Findings")], ...(can("oversight.manage") ? [["integrity", tr("بلاغات النزاهة", "Integrity reports")] as [string, string]] : []), ...(can("integrity.declare") ? [["declarations", tr("إفصاحاتي", "My declarations")] as [string, string]] : [])]} />
    {tab === "findings" && <Card><Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => setOpen(r.id)} cols={[{ key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> },
      { key: "t", label: tr("الملاحظة", "Finding"), render: (r: any) => <b>{r.title}</b> }, { key: "u", label: tr("الجهة", "Body"), render: (r: any) => name(byId.get(r.subject_unit_id)) },
      { key: "s", label: tr("الخطورة", "Severity"), sort: (r: any) => r.severity, render: (r: any) => sev(r.severity) }, { key: "st", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "closed" ? "ok" : "warn"}><SV v={r.status} /></Badge> },
      { key: "d", label: tr("الموعد", "Due"), render: (r: any) => <span style={{ color: r.overdue ? "var(--bad)" : undefined }}>{fmtDate(r.due_date)}</span> }]} /></Loader></Card>}
    {tab === "integrity" && <Card><Loader state={reports}><Table rows={reports.data ?? []} cols={[{ key: "ref", label: tr("الرقم", "Ref") }, { key: "category", label: tr("الفئة", "Category") },
      { key: "d", label: tr("الوصف", "Description"), render: (r: any) => <span className="small">{r.description}</span> }, { key: "status", label: tr("الحالة", "Status"), render: (r: any) => <Badge><SV v={r.status} /></Badge> },
      { key: "x", label: "", render: (r: any) => <select value="" onChange={(e) => e.target.value && act.run(async () => { await api(`/api/oversight/integrity-reports/${r.id}`, { body: { status: e.target.value } }); reports.reload(); })} style={{ width: 150 }}>
        <option value="">{tr("تحديث الحالة", "Update")}</option>{["assessing", "investigating", "referred", "closed_substantiated", "closed_unsubstantiated"].map((s) => <option key={s}>{s}</option>)}</select> }]} /></Loader></Card>}
    {tab === "declarations" && <Declarations list={decl} />}
    <ErrorNote error={act.error} />
    {open && <FindingModal id={open} onClose={() => { setOpen(null); list.reload(); }} />}
    {nf && <Modal title={tr("ملاحظة رقابية جديدة", "New audit finding")} onClose={() => setNf(null)} footer={<button className="btn primary" onClick={() => act.run(async () => { await api("/api/oversight/findings", { body: { ...nf, oversight_unit_id: units.find((u) => u.independence === "oversight")?.id, subject_unit_id: Number(nf.subject_unit_id), severity: Number(nf.severity) } }); setNf(null); list.reload(); })}>{tr("فتح الملاحظة", "Open finding")}</button>}>
      <div className="stack"><Field label={tr("الجهة محل الملاحظة", "Audited body")}><select value={nf.subject_unit_id ?? ""} onChange={(e) => setNf({ ...nf, subject_unit_id: e.target.value })}><option value="">—</option>{units.filter((u) => u.independence === "none").map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
        {(["title", "description", "recommendation"] as const).map((k) => <Field key={k} label={k}><textarea rows={2} value={nf[k] ?? ""} onChange={(e) => setNf({ ...nf, [k]: e.target.value })} /></Field>)}
        <div className="grid g2"><Field label={tr("الخطورة", "Severity")}><select value={nf.severity} onChange={(e) => setNf({ ...nf, severity: e.target.value })}>{[1, 2, 3, 4].map((n) => <option key={n}>{n}</option>)}</select></Field>
          <Field label={tr("الموعد", "Due")}><input type="date" onChange={(e) => setNf({ ...nf, due_date: e.target.value })} /></Field></div><ErrorNote error={act.error} /></div></Modal>}
  </>;
}

function FindingModal({ id, onClose }: { id: number; onClose: () => void }) {
  const { tr, fmtDate } = useI18n();
  const f = useApi<any>(`/api/oversight/findings/${id}`);
  const [text, setText] = useState("");
  const act = useAction();
  const d = f.data;
  return <Modal title={d ? `${d.ref} · ${d.title}` : "…"} onClose={onClose}><Loader state={f}>{d && <div className="stack">
    <div>{d.description}</div><div className="notice">{tr("التوصية", "Recommendation")}: {d.recommendation}</div>
    <div className="timeline">{d.responses.map((r: any, i: number) => <div key={i}><Badge tone={r.side === "oversight" ? "brand" : "info"}>{r.side}</Badge> <span className="small faint">{fmtDate(r.at)}</span><div>{r.text}</div>{r.action_plan && <div className="small muted">{r.action_plan} ({r.progress ?? 0}%)</div>}</div>)}</div>
    {(d.can_respond || d.can_close) && <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={tr("الرد أو ملاحظة القرار", "Response or decision note")} />}
    <div className="row">{d.can_respond && <button className="btn" onClick={() => act.run(async () => { f.setData(await api(`/api/oversight/findings/${id}/respond`, { body: { text, progress: 30 } })); setText(""); })}>{tr("إرسال الرد", "Respond")}</button>}
      {d.can_close && <><button className="btn primary" onClick={() => act.run(async () => f.setData(await api(`/api/oversight/findings/${id}/decide`, { body: { action: "close", note: text || "Verified" } })))}>{tr("إغلاق", "Close")}</button>
        <button className="btn danger" onClick={() => act.run(async () => f.setData(await api(`/api/oversight/findings/${id}/decide`, { body: { action: "escalate", note: text || "Escalated to council" } })))}>{tr("تصعيد للمجلس", "Escalate")}</button></>}</div>
    <ErrorNote error={act.error} /></div>}</Loader></Modal>;
}

function Declarations({ list }: { list: any }) {
  const { tr, fmtDate } = useI18n();
  const vendors = useApi<any[]>("/api/procurement/vendors");
  const [f, setF] = useState<any>({ nature: "family" });
  const act = useAction();
  return <Card title={tr("الإفصاح عن تضارب المصالح", "Conflict-of-interest declarations")}>
    <div className="small muted">{tr("بعد الإفصاح يمنعك النظام تلقائياً من اعتماد أو ترسية أو صرف أي شيء يخص هذا الطرف.", "Once declared, the system blocks you from approving, awarding or paying anything involving that party.")}</div>
    <div className="row" style={{ margin: "10px 0" }}><select value={f.vendor_id ?? ""} onChange={(e) => setF({ ...f, vendor_id: Number(e.target.value) })} style={{ maxWidth: 260 }}><option value="">{tr("المورد", "Vendor")}</option>{(vendors.data ?? []).map((v) => <option key={v.id} value={v.id}>{tr(v.name_ar, v.name_en)}</option>)}</select>
      <select value={f.nature} onChange={(e) => setF({ ...f, nature: e.target.value })} style={{ maxWidth: 160 }}>{["ownership", "family", "employment", "board", "other"].map((x) => <option key={x}>{x}</option>)}</select>
      <button className="btn primary sm" onClick={() => act.run(async () => { await api("/api/oversight/declarations", { body: f }); list.reload(); })}>{tr("إفصاح", "Declare")}</button></div>
    <Loader state={list}><div className="list">{(list.data ?? []).map((d: any) => <div key={d.id} className="row spread"><span>{d.nature} · vendor #{d.vendor_id ?? "–"} · company #{d.company_id ?? "–"}</span><span className="small faint">{fmtDate(d.declared_on)} {d.ended_on && `→ ${fmtDate(d.ended_on)}`}</span></div>)}</div></Loader>
    <ErrorNote error={act.error} /></Card>;
}

// ---------------------------------------------------------------- courts
export function Judiciary() {
  const { tr, name, fmtDate } = useI18n();
  const { can } = useAuth();
  const { byId } = useUnits();
  const stats = useApi<any>("/api/judiciary/stats");
  const cases = useApi<any[]>(can("judiciary.read") ? "/api/judiciary/cases" : null);
  const [open, setOpen] = useState<number | null>(null);
  return <>
    <PageHeader title={tr("القضاء المحلي", "Local courts")} sub={tr("القضاء مستقل تقنياً: السلطة التنفيذية ترى إحصاءات مجمعة فقط، والأحكام لا تُعدَّل بعد صدورها.", "The judiciary is technically independent: the executive sees aggregate statistics only, and judgments cannot be altered once issued.")} />
    <Loader state={stats}>{stats.data && <div className="grid g3">
      <Kpi label={tr("قضايا منظورة", "Pending cases")} value={stats.data.pending} />
      <Kpi label={tr("الوسيط حتى الحكم (يوم)", "Median days to judgment")} value={stats.data.median_days_to_judgment ?? "–"} />
      <Card title={tr("حسب النوع", "By kind")}><BarChart data={stats.data.by_kind.map((k: any) => ({ label: k.kind.replace(/_/g, " "), value: k.total }))} height={130} /></Card>
    </div>}</Loader>
    {!can("judiciary.read") && <div className="notice"><Gavel size={15} /> {stats.data?.note}</div>}
    {can("judiciary.read") && <Card title={tr("القضايا", "Cases")}><Loader state={cases}><Table rows={cases.data ?? []} onRow={(r: any) => setOpen(r.id)} cols={[{ key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> },
      { key: "t", label: tr("الموضوع", "Title"), render: (r: any) => r.title }, { key: "k", label: tr("النوع", "Kind"), render: (r: any) => <Badge><SV v={r.kind} /></Badge> },
      { key: "r", label: tr("الجهة المدعى عليها", "Respondent"), render: (r: any) => r.respondent_unit_id ? name(byId.get(r.respondent_unit_id)) : "–" },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "judgment" ? "ok" : "warn"}><SV v={r.status} /></Badge> }, { key: "f", label: tr("القيد", "Filed"), render: (r: any) => fmtDate(r.filed_at) }]} /></Loader></Card>}
    {open && <CourtCaseModal id={open} onClose={() => { setOpen(null); cases.reload(); stats.reload(); }} />}
  </>;
}

function CourtCaseModal({ id, onClose }: { id: number; onClose: () => void }) {
  const { tr, fmtDate } = useI18n();
  const { can } = useAuth();
  const c = useApi<any>(`/api/judiciary/cases/${id}`);
  const [j, setJ] = useState<any>({ outcome: "upheld", summary: "", text: "" });
  const [hearing, setHearing] = useState("");
  const act = useAction();
  const d = c.data;
  return <Modal title={d ? `${d.ref} · ${d.title}` : "…"} onClose={onClose}><Loader state={c}>{d && <div className="stack">
    <div className="kv">{d.parties.map((p: any, i: number) => <div key={i}><span>{p.role}</span><b>{p.name}</b></div>)}</div>
    {d.parties.find((p: any) => p.grounds) && <div className="notice small">{d.parties.find((p: any) => p.grounds).grounds}</div>}
    {d.violation && <div className="notice">{tr("المخالفة", "Violation")} {d.violation.ref}: {d.violation.kind} · {d.violation.fine_amount} · {d.violation.appeal_status}</div>}
    <div className="timeline">{d.hearings.map((h: any) => <div key={h.id}>{fmtDate(h.at)} · {h.room} {h.outcome && <span className="small muted">— {h.outcome}</span>}</div>)}</div>
    {d.judgment ? <div className="notice ok"><b>{tr("الحكم", "Judgment")}: {d.judgment.outcome}</b><div>{d.judgment.summary}</div><div className="small num faint">sha256 {d.judgment.sha256.slice(0, 16)}…</div>
      {d.judgment.corrections.map((x: any, i: number) => <div key={i} className="small">{tr("تصحيح", "Correction")}: {x.text}</div>)}</div> : <>
      {can("judiciary.manage") && <div className="row"><input type="datetime-local" value={hearing} onChange={(e) => setHearing(e.target.value)} style={{ maxWidth: 240 }} /><button className="btn sm" onClick={() => act.run(async () => c.setData(await api(`/api/judiciary/cases/${id}/hearings`, { body: { at: new Date(hearing).toISOString(), room: "1" } })))}>{tr("جدولة جلسة", "Schedule hearing")}</button></div>}
      {can("judiciary.judge") && <div className="stack"><select value={j.outcome} onChange={(e) => setJ({ ...j, outcome: e.target.value })}>{["upheld", "cancelled", "modified", "for_claimant", "for_respondent", "dismissed"].map((o) => <option key={o}>{o}</option>)}</select>
        {j.outcome === "modified" && <input placeholder={tr("الغرامة المعدلة", "Modified fine")} onChange={(e) => setJ({ ...j, modified_fine: e.target.value })} />}
        <input placeholder={tr("ملخص المنطوق", "Summary")} value={j.summary} onChange={(e) => setJ({ ...j, summary: e.target.value })} />
        <textarea placeholder={tr("نص الحكم", "Judgment text")} value={j.text} onChange={(e) => setJ({ ...j, text: e.target.value })} />
        <button className="btn primary" onClick={() => act.run(async () => c.setData(await api(`/api/judiciary/cases/${id}/judgment`, { body: j })))}>{tr("إصدار الحكم (نهائي وغير قابل للتعديل)", "Issue judgment (final, immutable)")}</button></div>}</>}
    <ErrorNote error={act.error} /></div>}</Loader></Modal>;
}

export function Legislation() {
  const { tr, fmtDate } = useI18n();
  const { can } = useAuth();
  const list = useApi<any[]>("/api/judiciary/regulations");
  const [f, setF] = useState<any>(null);
  const [vote, setVote] = useState<{ id: number; action: "enact" | "reject" | "repeal" } | null>(null);
  const [voteNote, setVoteNote] = useState("");
  const act = useAction();
  const stage = (id: number, action: "submit" | "enact" | "reject" | "repeal") => {
    if (action !== "submit") {
      setVote({ id, action });
      setVoteNote("");
      return;
    }
    return act.run(async () => { await api(`/api/judiciary/regulations/${id}/stage`, { body: { action } }); list.reload(); });
  };
  const recordVote = () => {
    if (!vote || voteNote.trim().length < 5) return;
    void act.run(async () => {
      await api(`/api/judiciary/regulations/${vote.id}/stage`, { body: { action: vote.action, note: voteNote.trim() } });
      setVote(null);
      setVoteNote("");
      list.reload();
    });
  };
  const voteAction = vote?.action === "enact" ? tr("إقرار", "Enact")
    : vote?.action === "reject" ? tr("إعادة", "Send back") : tr("إلغاء", "Repeal");
  return <>
    <PageHeader title={tr("اللوائح المحلية", "Local regulations")} sub={tr("تصوغها السلطة التنفيذية ويقرها المجلس المحلي، ولا يقر الصائغ لائحته. النافذ منها منشور للعموم في بوابة المواطنين.", "Drafted by the executive, enacted by the council — never by the drafter. Enacted by-laws are public in the citizen portal.")}
      actions={can("legislation.draft") && <button className="btn primary" onClick={() => setF({})}>{tr("مسودة لائحة", "Draft regulation")}</button>} />
    <ErrorNote error={act.error} />
    <Card><Loader state={list}><Table rows={list.data ?? []} cols={[{ key: "ref", label: tr("الرقم", "Ref") }, { key: "t", label: tr("العنوان", "Title"), render: (r: any) => tr(r.title_ar, r.title_en) },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "enacted" ? "ok" : r.status === "council_review" ? "warn" : undefined}><SV v={r.status} /></Badge> }, { key: "e", label: tr("الإقرار", "Enacted"), render: (r: any) => fmtDate(r.enacted_on) },
      { key: "x", label: "", render: (r: any) => <span className="row">{r.status === "draft" && can("legislation.draft") && <button className="btn sm" onClick={() => stage(r.id, "submit")}>{tr("رفع للمجلس", "Send to council")}</button>}
        {r.status === "council_review" && can("legislation.enact") && <><button className="btn sm primary" onClick={() => stage(r.id, "enact")}>{tr("إقرار", "Enact")}</button><button className="btn sm" onClick={() => stage(r.id, "reject")}>{tr("إعادة", "Send back")}</button></>}
        {r.status === "enacted" && can("legislation.enact") && <button className="btn sm ghost" onClick={() => stage(r.id, "repeal")}>{tr("إلغاء", "Repeal")}</button>}</span> }]} /></Loader></Card>
    {vote && <Modal title={tr("تسجيل تصويت المجلس", "Record council vote")} onClose={() => { if (!act.busy) setVote(null); }}
      footer={<>
        <button className="btn" disabled={act.busy} onClick={() => setVote(null)}>{tr("إلغاء", "Cancel")}</button>
        <button className="btn primary" disabled={act.busy || voteNote.trim().length < 5} onClick={recordVote}>{voteAction}</button>
      </>}>
      <div className="stack">
        <p>{tr("سجّل مرجع المحضر ونتيجة التصويت الفعلي للمجلس قبل حفظ القرار.", "Enter the council minutes reference and actual vote result before recording the decision.")}</p>
        <Field label={tr("مرجع المحضر ونتيجة التصويت", "Minutes reference and vote result")}>
          <textarea rows={3} value={voteNote} onChange={(e) => setVoteNote(e.target.value)} placeholder={tr("مثال: محضر م-17، 8 مؤيدين و2 معارضين", "e.g. Minutes M-17, 8 in favor and 2 opposed")} />
        </Field>
        <ErrorNote error={act.error} />
      </div>
    </Modal>}
    {f && <Modal title={tr("مسودة لائحة", "Draft regulation")} onClose={() => setF(null)} footer={<button className="btn primary" onClick={() => act.run(async () => { await api("/api/judiciary/regulations", { body: f }); setF(null); list.reload(); })}>{tr("حفظ", "Save")}</button>}>
      <div className="stack"><input placeholder={tr("العنوان بالعربية", "Arabic title")} onChange={(e) => setF({ ...f, title_ar: e.target.value })} /><input placeholder={tr("العنوان بالإنجليزية", "English title")} onChange={(e) => setF({ ...f, title_en: e.target.value })} />
        <textarea rows={8} placeholder={tr("النص", "Text")} onChange={(e) => setF({ ...f, body: e.target.value })} /><ErrorNote error={act.error} /></div></Modal>}
  </>;
}

// ---------------------------------------------------------------- public safety
export function Safety() {
  const { tr, name, fmtNum } = useI18n();
  const { can } = useAuth();
  const [days, setDays] = useState(90);
  const s = useApi<any>("/api/police/stats", { days });
  const g = useApi<any>("/api/police/grid", { days });
  const districts = useApi<any>("/api/ops/layers/districts");
  const [rec, setRec] = useState<any>(null);
  const act = useAction();
  const layers: LayerData[] = useMemo(() => {
    const out: LayerData[] = [];
    if (districts.data) out.push({ key: "districts", data: districts.data, style: () => ({ color: "#127783", weight: 1, fillOpacity: 0.03 }), popup: (f: any) => f.properties.name_en });
    if (g.data) { const max = Math.max(1, ...g.data.features.map((f: any) => f.properties.reports));
      out.push({ key: "grid", data: g.data, style: (f: any) => ({ color: "#b3261e", weight: 0, fillOpacity: 0.15 + 0.6 * f.properties.reports / max }), popup: (f: any) => `${f.properties.reports}` }); }
    return out;
  }, [g.data, districts.data]);
  const CAT: Record<string, [string, string]> = { traffic_accident: ["حوادث مرورية", "Traffic accidents"], theft: ["سرقات", "Theft"], vandalism: ["تخريب", "Vandalism"], public_order: ["إخلال بالنظام", "Public order"], noise: ["إزعاج", "Noise"], unsafe_area: ["مواقع غير آمنة", "Unsafe areas"], other: ["أخرى", "Other"] };
  return <>
    <PageHeader title={tr("السلامة العامة", "Public safety")} sub={s.data?.privacy && tr("بيانات مكانية مجمعة فقط — لا أشخاص ولا تنبؤ بالأفراد. الخلايا التي تقل بلاغاتها عن 3 مخفية.", "Aggregate, place-based data only — no individuals and no person-level prediction. Cells with fewer than 3 reports are hidden.")}
      actions={<div className="row"><select value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 120 }}>{[30, 90, 180].map((d) => <option key={d} value={d}>{d} {tr("يوم", "days")}</option>)}</select>
        {can("police.manage") && <button className="btn primary" onClick={() => setRec({ category: "theft", severity: 1, occurred_at: new Date().toISOString().slice(0, 16) })}>{tr("تسجيل بلاغ", "Record report")}</button>}</div>} />
    <div className="grid g2">
      <Card title={tr("الخريطة الحرارية (شبكة 250م)", "Heat grid (250 m cells)")}><div style={{ height: 380 }}><MapView layers={layers} fitKey="safety" /></div></Card>
      <div className="stack">
        <Loader state={s}>{s.data && <><Card title={tr("حسب الفئة", "By category")}><BarChart data={Object.entries(s.data.by_category).map(([k, v]) => ({ label: tr(...(CAT[k] ?? [k, k])), value: v as number }))} height={150} /></Card>
          <Card title={tr("حسب الساعة", "By hour of day")}><BarChart data={s.data.by_hour.map((v: number, h: number) => ({ label: String(h), value: v }))} height={130} /></Card></>}</Loader>
      </div>
    </div>
    <Card title={tr("الأحياء: البلاغات مقابل ساعات الدوريات", "Districts: reports vs patrol hours")}><Loader state={s}><Table rows={s.data?.districts ?? []} cols={[{ key: "n", label: tr("الحي", "District"), render: (r: any) => name(r) },
      { key: "reports", label: tr("البلاغات", "Reports"), num: true }, { key: "per_10k", label: tr("لكل 10 آلاف", "Per 10k"), num: true }, { key: "serious", label: tr("جسيمة", "Serious"), num: true },
      { key: "patrol_hours", label: tr("ساعات الدوريات", "Patrol hours"), num: true, render: (r: any) => fmtNum(r.patrol_hours) }, { key: "r", label: tr("بلاغ/100 ساعة", "Reports per 100 h"), num: true, render: (r: any) => r.reports_per_100_patrol_hours ?? "–" }]} /></Loader></Card>
    {rec && <Modal title={tr("تسجيل بلاغ سلامة", "Record safety report")} onClose={() => setRec(null)} footer={<button className="btn primary" onClick={() => act.run(async () => { await api("/api/police/reports", { body: { ...rec, lat: Number(rec.lat), lng: Number(rec.lng), occurred_at: new Date(rec.occurred_at).toISOString() } }); setRec(null); s.reload(); g.reload(); })}>{tr("حفظ", "Save")}</button>}>
      <div className="grid g2"><Field label={tr("الفئة", "Category")}><select value={rec.category} onChange={(e) => setRec({ ...rec, category: e.target.value })}>{Object.entries(CAT).map(([k, v]) => <option key={k} value={k}>{tr(...v)}</option>)}</select></Field>
        <Field label={tr("الوقت", "Time")}><input type="datetime-local" value={rec.occurred_at} onChange={(e) => setRec({ ...rec, occurred_at: e.target.value })} /></Field>
        <Field label="lat"><input value={rec.lat ?? ""} onChange={(e) => setRec({ ...rec, lat: e.target.value })} /></Field><Field label="lng"><input value={rec.lng ?? ""} onChange={(e) => setRec({ ...rec, lng: e.target.value })} /></Field></div>
      <textarea placeholder={tr("وصف المكان والحدث فقط — بدون أسماء أو أرقام هويات أو لوحات", "Describe the place and event only — no names, ID numbers or plates")} onChange={(e) => setRec({ ...rec, summary: e.target.value })} />
      <ErrorNote error={act.error} /></Modal>}
  </>;
}
