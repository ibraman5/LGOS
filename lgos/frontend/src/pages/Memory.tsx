import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { Badge, Card, ErrorNote, Field, Loader, Modal, PageHeader, Progress, StatusBadge, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

type Tab = "decisions" | "directives" | "lessons" | "handovers" | "search";

export default function Memory() {
  const { t } = useI18n();
  const [sp, setSp] = useSearchParams();
  const tab = (sp.get("tab") as Tab) || (sp.get("brief") ? "handovers" : "decisions");
  return (
    <>
      <PageHeader title={t("mem_title")} sub={t("mem_sub")} />
      <Tabs value={tab} onChange={(v) => setSp({ tab: v })} items={[["decisions", t("decisions")], ["directives", t("directives")], ["lessons", t("lessons")], ["handovers", t("handovers")], ["search", t("search")]]} />
      {tab === "decisions" && <Decisions openId={sp.get("decision")} />}
      {tab === "directives" && <Directives />}
      {tab === "lessons" && <Lessons />}
      {tab === "handovers" && <Handovers openId={sp.get("brief")} />}
      {tab === "search" && <SearchTab />}
    </>
  );
}

function Decisions({ openId }: { openId: string | null }) {
  const { t, fmtDate } = useI18n();
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useApi<any[]>("/api/memory/decisions", { status: status || undefined });
  const [open, setOpen] = useState<number | null>(openId ? Number(openId) : null);
  const [creating, setCreating] = useState(false);
  return (
    <Card actions={<>
      <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
        <option value="">{t("all")}</option>{["draft", "proposed", "approved", "rejected", "superseded"].map((s) => <option key={s}>{s}</option>)}</select>
      {can("memory.write") && <button className="btn primary" onClick={() => setCreating(true)}><Plus size={15} />{t("new_decision")}</button>}</>}>
      <Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => setOpen(r.id)} cols={[
        { key: "ref", label: "Ref", render: (r: any) => <span className="num small">{r.ref}</span> },
        { key: "title", label: t("title"), render: (r: any) => <span style={{ fontWeight: 500 }}>{r.title}</span> },
        { key: "kind", label: t("category"), render: (r: any) => <Badge>{r.kind}</Badge> },
        { key: "status", label: t("status"), render: (r: any) => <StatusBadge status={r.status} /> },
        { key: "outcomes", label: t("outcomes"), render: (r: any) => r.outcomes.length ? <span className="row">{r.outcomes.map((o: any, i: number) => <StatusBadge key={i} status={o.assessment} />)}</span> : "–" },
        { key: "decided_at", label: t("date"), render: (r: any) => fmtDate(r.decided_at), sort: (r: any) => r.decided_at ?? "" },
        { key: "source", label: t("source"), render: (r: any) => r.source !== "manual" ? <Badge tone="info">{r.source}</Badge> : "" }]} /></Loader>
      {open && <DecisionView id={open} onClose={() => { setOpen(null); list.reload(); }} />}
      {creating && <NewDecision onClose={() => setCreating(false)} onCreated={(id) => { setCreating(false); list.reload(); setOpen(id); }} />}
    </Card>
  );
}

function DecisionView({ id, onClose }: { id: number; onClose: () => void }) {
  const { t, tr, fmtDate } = useI18n();
  const { me, can } = useAuth();
  const isGovernor = me?.grants.some((g) => g.role === "governor" && !g.delegated) ?? false;
  const d = useApi<any>(`/api/memory/decisions/${id}`);
  const a = useAction();
  const [note, setNote] = useState("");
  const [oc, setOc] = useState({ metric: "", expected: "", actual: "", assessment: "partial" });
  const act = (path: string, body?: unknown) => a.run(async () => { await api(`/api/memory/decisions/${id}/${path}`, { method: "POST", body }); d.reload(); });
  const x = d.data;
  return (
    <Modal title={x ? `${x.ref} – ${x.title}` : "…"} onClose={onClose}>
      <Loader state={d}>{x && <div className="stack">
        <div className="row"><StatusBadge status={x.status} /><Badge>{x.kind}</Badge><span className="small faint">{x.proposed_by_name}{x.approved_by_name && ` → ${x.approved_by_name}`} · {fmtDate(x.decided_at ?? x.created_at)}</span></div>
        <div><div className="small muted">{t("context")}</div><div style={{ whiteSpace: "pre-wrap" }}>{x.context}</div></div>
        <div><div className="small muted">{t("decision_text")}</div><div style={{ fontWeight: 500 }}>{x.decision_text}</div></div>
        <div><div className="small muted">{t("rationale")}</div><div style={{ whiteSpace: "pre-wrap" }}>{x.rationale}</div></div>
        {x.options?.length > 0 && <div className="row">{x.options.map((o: any, i: number) => <Badge key={i} tone={o.chosen ? "ok" : undefined}>{o.title}</Badge>)}</div>}
        {x.expected_outcomes?.length > 0 && <div><div className="small muted">{t("expected_outcomes")}</div>
          {x.expected_outcomes.map((e: any, i: number) => <div key={i} className="small">• {e.metric}: {e.baseline ? `${e.baseline} → ` : ""}{String(e.target ?? "")} {e.by ? `(${e.by})` : ""}</div>)}</div>}
        <div><div className="small muted">{t("outcomes")}</div>
          {x.outcomes.length ? <Table rows={x.outcomes} cols={[{ key: "metric", label: t("metric") }, { key: "expected", label: t("expected") }, { key: "actual", label: t("actual") },
            { key: "assessment", label: t("assessment"), render: (o: any) => <StatusBadge status={o.assessment} /> }, { key: "at", label: t("date"), render: (o: any) => fmtDate(o.at) }]} /> : <span className="faint">—</span>}</div>
        {x.review_date && <div className="small">{t("review_date")}: {fmtDate(x.review_date)}</div>}
        <ErrorNote error={a.error} />
        {x.status === "draft" && x.proposed_by === me?.user.id && <button className="btn primary" onClick={() => act("propose")}>{t("propose")}</button>}
        {x.status === "proposed" && (x.kind === "regulatory" ? can("legislation.enact") : can("decision.approve") && isGovernor)
          && (x.proposed_by !== me?.user.id || (x.kind !== "regulatory" && isGovernor)) && <div className="row">
          <input placeholder={x.kind === "regulatory" ? tr("مرجع المحضر ونتيجة التصويت", "Council minutes reference and vote result") : t("note")}
                 value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1 }} />
          <button className="btn primary" disabled={note.trim().length < (x.kind === "regulatory" ? 5 : 3)} onClick={() => act("approve", { note })}>{t("approve")}</button>
          {x.proposed_by !== me?.user.id && <button className="btn danger" disabled={note.trim().length < (x.kind === "regulatory" ? 5 : 3)} onClick={() => act("reject", { note })}>{t("reject")}</button>}
        </div>}
        {x.status === "approved" && can("memory.write") && <div className="card" style={{ background: "var(--surface-2)", boxShadow: "none" }}>
          <h3>{t("record_outcome")}</h3>
          <div className="grid g4" style={{ marginTop: 8 }}>
            <input placeholder={t("metric")} value={oc.metric} onChange={(e) => setOc({ ...oc, metric: e.target.value })} />
            <input placeholder={t("expected")} value={oc.expected} onChange={(e) => setOc({ ...oc, expected: e.target.value })} />
            <input placeholder={t("actual")} value={oc.actual} onChange={(e) => setOc({ ...oc, actual: e.target.value })} />
            <select value={oc.assessment} onChange={(e) => setOc({ ...oc, assessment: e.target.value })}>{["achieved", "partial", "not_achieved", "too_early"].map((s) => <option key={s}>{s}</option>)}</select>
          </div>
          <button className="btn" style={{ marginTop: 8 }} disabled={!oc.metric || !oc.actual} onClick={() => act("outcomes", oc).then(() => setOc({ metric: "", expected: "", actual: "", assessment: "partial" }))}>{t("save")}</button>
        </div>}
      </div>}</Loader>
    </Modal>
  );
}

function NewDecision({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const { t, name } = useI18n();
  const { units } = useUnits();
  const a = useAction();
  const [f, setF] = useState({ title: "", kind: "administrative", context: "", decision_text: "", rationale: "", review_date: "", unit_ids: [] as number[] });
  const save = () => a.run(async () => {
    const d = await api("/api/memory/decisions", { body: { ...f, review_date: f.review_date || null, links: f.unit_ids.map((id) => ({ entity_type: "org_unit", entity_id: id })) } });
    onCreated(d.id);
  });
  return (
    <Modal title={t("new_decision")} onClose={onClose} footer={<><button className="btn" onClick={onClose}>{t("cancel")}</button><button className="btn primary" disabled={a.busy} onClick={save}>{t("save")}</button></>}>
      <Field label={t("title")}><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <div className="grid g2">
        <Field label={t("category")}><select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{["administrative", "financial", "structural", "policy", "development", "regulatory", "operational"].map((k) => <option key={k}>{k}</option>)}</select></Field>
        <Field label={t("review_date")}><input type="date" value={f.review_date} onChange={(e) => setF({ ...f, review_date: e.target.value })} /></Field>
      </div>
      <Field label={t("context")}><textarea value={f.context} onChange={(e) => setF({ ...f, context: e.target.value })} /></Field>
      <Field label={t("decision_text")}><textarea value={f.decision_text} onChange={(e) => setF({ ...f, decision_text: e.target.value })} /></Field>
      <Field label={t("rationale")}><textarea value={f.rationale} onChange={(e) => setF({ ...f, rationale: e.target.value })} /></Field>
      <Field label={t("units")}><select multiple style={{ minHeight: 100 }} value={f.unit_ids.map(String)} onChange={(e) => setF({ ...f, unit_ids: [...e.target.selectedOptions].map((o) => Number(o.value)) })}>
        {units.filter((u) => !u.restricted).map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
      <ErrorNote error={a.error} />
    </Modal>
  );
}

function Directives() {
  const { t, fmtDate, name } = useI18n();
  const { can } = useAuth();
  const { byId, units } = useUnits();
  const list = useApi<any[]>("/api/memory/directives");
  const [issuing, setIssuing] = useState(false);
  const [f, setF] = useState({ text: "", unit_id: "", due_date: "" });
  const [upd, setUpd] = useState<any | null>(null);
  const a = useAction();
  return (
    <Card actions={can("directive.issue") && <button className="btn primary" onClick={() => setIssuing(true)}><Plus size={15} />{t("issue_directive")}</button>}>
      <Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => can("directive.update") && r.status !== "done" && setUpd({ ...r, note: "", progress_new: r.progress })} cols={[
        { key: "ref", label: "Ref", render: (r: any) => <span className="small num">{r.ref}</span> },
        { key: "text", label: t("details"), render: (r: any) => <div><div>{r.text}</div><div className="small faint">{r.issued_by_name} · {fmtDate(r.issued_at)}</div></div> },
        { key: "unit", label: t("unit"), render: (r: any) => name(byId.get(r.unit_id)) },
        { key: "due", label: t("due_date"), render: (r: any) => <span>{fmtDate(r.due_date)} {r.overdue && <Badge tone="bad">{t("overdue")}</Badge>}</span>, sort: (r: any) => r.due_date },
        { key: "progress", label: t("progress"), render: (r: any) => <div style={{ minWidth: 90 }}><Progress value={r.progress} /><span className="small num">{r.progress}%</span></div>, sort: (r: any) => r.progress },
        { key: "status", label: t("status"), render: (r: any) => <StatusBadge status={r.status} /> }]} /></Loader>
      {issuing && <Modal title={t("issue_directive")} onClose={() => setIssuing(false)} footer={<button className="btn primary" disabled={a.busy}
          onClick={() => a.run(async () => { await api("/api/memory/directives", { body: { ...f, unit_id: Number(f.unit_id) } }); setIssuing(false); list.reload(); })}>{t("save")}</button>}>
        <Field label={t("details")}><textarea value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} /></Field>
        <div className="grid g2"><Field label={t("unit")}><select value={f.unit_id} onChange={(e) => setF({ ...f, unit_id: e.target.value })}><option value="">—</option>
          {units.filter((u) => !u.restricted).map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
          <Field label={t("due_date")}><input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field></div>
        <ErrorNote error={a.error} /></Modal>}
      {upd && <Modal title={`${upd.ref} – ${t("update_progress")}`} onClose={() => setUpd(null)} footer={<button className="btn primary" disabled={a.busy || upd.note.length < 2}
          onClick={() => a.run(async () => { await api(`/api/memory/directives/${upd.id}/progress`, { body: { progress: upd.progress_new, note: upd.note } }); setUpd(null); list.reload(); })}>{t("save")}</button>}>
        <div>{upd.text}</div>
        <Field label={`${t("progress")}: ${upd.progress_new}%`}><input type="range" min={0} max={100} step={5} value={upd.progress_new} onChange={(e) => setUpd({ ...upd, progress_new: Number(e.target.value) })} /></Field>
        <Field label={t("note")}><input value={upd.note} onChange={(e) => setUpd({ ...upd, note: e.target.value })} /></Field>
        {upd.progress_notes?.length > 0 && <div className="list small">{upd.progress_notes.map((n: any, i: number) => <div key={i}>{fmtDate(n.at)} · {n.by}: {n.note} ({n.progress}%)</div>)}</div>}
        <ErrorNote error={a.error} /></Modal>}
    </Card>
  );
}

function Lessons() {
  const { t, fmtDate } = useI18n();
  const list = useApi<any[]>("/api/memory/lessons");
  return <Card><Loader state={list}><div className="list">{(list.data ?? []).map((l) => (
    <div key={l.id}><div style={{ fontWeight: 500 }}>{l.title}</div><div className="muted">{l.body}</div><div className="small faint">{fmtDate(l.created_at)}</div></div>))}
    {!list.data?.length && <div className="empty">{t("empty")}</div>}</div></Loader></Card>;
}

function Handovers({ openId }: { openId: string | null }) {
  const { t, fmtDate, name, fmtMoney, fmtPct } = useI18n();
  const list = useApi<any[]>("/api/memory/handover");
  const [id, setId] = useState<string | null>(openId);
  const b = useApi<any>(id ? `/api/memory/handover/brief/${id}` : null);
  useEffect(() => setId(openId), [openId]);
  const c = b.data?.content;
  return (
    <div className="grid" style={{ gridTemplateColumns: "minmax(260px, 340px) minmax(0, 1fr)" }}>
      <Card><Loader state={list}><div className="list">{(list.data ?? []).map((h) => (
        <button key={h.id} className="btn ghost" style={{ justifyContent: "space-between", whiteSpace: "normal", textAlign: "start" }} onClick={() => setId(String(h.id))}>
          <span>{name({ name_ar: h.unit_name_ar, name_en: h.unit_name_en })}<div className="small faint">{fmtDate(h.generated_at)} · {h.trigger}</div></span></button>))}
        {!list.data?.length && <div className="empty">{t("empty")}</div>}</div></Loader></Card>
      <Card title={c ? `${t("handover")}: ${name(c.unit)}` : t("handover")}>
        {!id && <div className="empty">{t("handovers")}</div>}
        {id && <Loader state={b}>{c && <div className="stack">
          <div className="row small muted">{c.people.outgoing && <span>← {c.people.outgoing}</span>}{c.people.incoming && <span>→ {c.people.incoming}</span>}<span>{t("headcount")}: {c.people.headcount}</span>
            <span>{c.unit.sub_units} sub-units</span></div>
          <div className="grid g3">
            <div className="kpi"><span className="label">{t("allocated")} {c.budget.year}</span><span className="value num">{fmtMoney(c.budget.allocated)}</span><span className="sub">{t("execution")} {fmtPct(c.budget.execution_rate)}</span></div>
            <div className="kpi"><span className="label">{t("kpi_open_requests")}</span><span className="value num">{c.services.open_requests}</span><span className="sub">{c.services.overdue_requests} {t("kpi_overdue")}</span></div>
            <div className="kpi"><span className="label">{t("directives")}</span><span className="value num">{c.open_directives.length}</span><span className="sub">{c.open_directives.filter((d: any) => d.overdue).length} {t("overdue")}</span></div>
          </div>
          {c.open_directives.length > 0 && <div><h3>{t("directives")}</h3><div className="list">{c.open_directives.map((d: any) => <div key={d.id} className="small">{d.ref}: {d.text} — {d.progress}% {d.overdue && <Badge tone="bad">{t("overdue")}</Badge>}</div>)}</div></div>}
          {c.decisions_needing_review.length > 0 && <div><h3>{t("review_due")}</h3>{c.decisions_needing_review.map((d: any) => <div key={d.id} className="small">{d.ref}: {d.title}</div>)}</div>}
          <div><h3>{t("recent_decisions")}</h3><div className="list">{c.recent_decisions.map((d: any) => (
            <div key={d.id} className="small"><strong>{d.ref}</strong> {d.title} <span className="row" style={{ display: "inline-flex" }}>{d.outcomes.map((o: any, i: number) => <StatusBadge key={i} status={o.assessment} />)}</span></div>))}</div></div>
          <div><h3>{t("layer_projects")}</h3><Table rows={c.active_projects} cols={[{ key: "n", label: t("title"), render: (p: any) => name(p) },
            { key: "p", label: t("progress"), num: true, render: (p: any) => `${p.progress}% / ${p.planned_progress}%` }, { key: "d", label: "", render: (p: any) => p.delayed ? <Badge tone="warn">{t("delayed")}</Badge> : "" }]} /></div>
          {c.lessons.length > 0 && <div><h3>{t("lessons")}</h3>{c.lessons.map((l: any) => <div key={l.id} className="small"><strong>{l.title}</strong> — {l.body}</div>)}</div>}
          {c.structural_history.length > 0 && <div><h3>{t("history")}</h3>{c.structural_history.map((h: any, i: number) => <div key={i} className="small">{fmtDate(h.at)} · {h.change} {h.justification && `— ${h.justification}`}</div>)}</div>}
          <div className="small faint">{t("sources")}: {c.sources.join(", ")}</div>
        </div>}</Loader>}
      </Card>
    </div>
  );
}

function SearchTab() {
  const { t, fmtDate } = useI18n();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any[] | null>(null);
  const a = useAction();
  return (
    <Card>
      <form className="row" onSubmit={(e) => { e.preventDefault(); a.run(async () => setRes(await api("/api/memory/search", { params: { q } }))); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("search")} style={{ flex: 1 }} />
        <button className="btn primary" disabled={q.length < 2}><Search size={15} />{t("search")}</button>
      </form>
      <ErrorNote error={a.error} />
      {res && <div className="list" style={{ marginTop: 10 }}>{res.map((r) => (
        <a key={r.type + r.id} href={r.type === "decision" ? `/memory?decision=${r.id}` : r.type === "directive" ? "/memory?tab=directives" : "/memory?tab=lessons"} style={{ color: "inherit" }}>
          <div className="row"><Badge tone="info">{r.type}</Badge><strong>{r.ref ?? ""} {r.title}</strong>{r.status && <StatusBadge status={r.status} />}</div>
          <div className="small muted">{r.snippet}</div><div className="small faint">{fmtDate(r.date)}</div></a>))}
        {!res.length && <div className="empty">{t("empty")}</div>}</div>}
    </Card>
  );
}
