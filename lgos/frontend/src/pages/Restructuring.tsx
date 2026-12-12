import { useEffect, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { CheckCircle2, GitMerge, Plus, Trash2, XCircle } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { Badge, Card, ErrorNote, Field, Kpi, Loader, PageHeader, StatusBadge, Table, useAction, useApi } from "../ui";
import { invalidateUnits, useUnits, type Unit } from "../units";

const OPS = ["merge_units", "split_unit", "move_unit", "detach_to_head", "create_unit", "rename_unit", "convert_to_authority", "convert_to_company", "archive_unit"];

export function PlanList() {
  const { t, fmtDate } = useI18n();
  const { can } = useAuth();
  const nav = useNavigate();
  const plans = useApi<any[]>("/api/restructuring/plans");
  return (
    <>
      <PageHeader title={t("rs_title")} sub={t("rs_sub")} actions={can("org.restructure.draft") && <button className="btn primary" onClick={() => nav("/restructuring/new")}><Plus size={16} />{t("new_plan")}</button>} />
      <Card><Loader state={plans}><Table rows={plans.data ?? []} onRow={(r: any) => nav(`/restructuring/${r.id}`)} cols={[
        { key: "ref", label: "Ref", render: (r: any) => <span className="num">{r.ref}</span> },
        { key: "title", label: t("title"), render: (r: any) => <span style={{ fontWeight: 500 }}>{r.title}</span> },
        { key: "ops", label: t("operations"), render: (r: any) => (Array.isArray(r.operations) ? r.operations : []).map((o: any) => t(`op_${o.op_type}`)).join("، ") },
        { key: "status", label: t("status"), render: (r: any) => <StatusBadge status={r.status} /> },
        { key: "source", label: t("source"), render: (r: any) => <Badge>{r.source}</Badge> },
        { key: "created_at", label: t("date"), render: (r: any) => fmtDate(r.created_at), sort: (r: any) => r.created_at }]} /></Loader></Card>
    </>
  );
}

type Op = { op_type: string; params: Record<string, any> };

function UnitSelect({ units, value, onChange, allowNone, multi }: { units: Unit[]; value: any; onChange: (v: any) => void; allowNone?: boolean; multi?: boolean }) {
  const { name } = useI18n();
  const opts = units.filter((u) => !u.restricted && u.status === "active");
  if (multi) return (
    <select multiple value={(value ?? []).map(String)} style={{ minHeight: 110 }} onChange={(e) => onChange([...e.target.selectedOptions].map((o) => Number(o.value)))}>
      {opts.map((u) => <option key={u.id} value={u.id}>{name(u)} ({u.code})</option>)}
    </select>);
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : e.target.value.startsWith("new:") ? e.target.value : Number(e.target.value))}>
      {allowNone !== false && <option value="">—</option>}
      {opts.map((u) => <option key={u.id} value={u.id}>{name(u)} ({u.code})</option>)}
    </select>);
}

function OpEditor({ op, units, onChange, readOnly }: { op: Op; units: Unit[]; onChange: (o: Op) => void; readOnly: boolean }) {
  const { t, locale } = useI18n();
  const p = op.params;
  const set = (k: string, v: any) => onChange({ ...op, params: { ...p, [k]: v } });
  const types = useApi<any[]>("/api/settings/unit-types");
  const typeSel = (k: string, kinds?: string[]) => (
    <select value={p[k] ?? ""} onChange={(e) => set(k, e.target.value)}><option value="">—</option>
      {types.data?.filter((x) => !kinds || kinds.includes(x.kind)).map((x) => <option key={x.key} value={x.key}>{locale === "ar" ? x.name_ar : x.name_en}</option>)}</select>);
  const text = (k: string, label: string) => <Field label={label}><input value={p[k] ?? ""} onChange={(e) => set(k, e.target.value)} /></Field>;
  return (
    <fieldset disabled={readOnly} style={{ border: 0, padding: 0, margin: 0 }} className="grid g2">
      {op.op_type === "merge_units" && <>
        <Field label={t("sources_units")}><UnitSelect multi units={units} value={p.source_ids} onChange={(v) => set("source_ids", v)} /></Field>
        <Field label={t("target")}><UnitSelect units={units} value={p.target_id} onChange={(v) => set("target_id", v)} /></Field></>}
      {["move_unit", "detach_to_head", "rename_unit", "archive_unit", "convert_to_authority", "convert_to_company", "split_unit"].includes(op.op_type) &&
        <Field label={t("unit")}><UnitSelect units={units} value={p.unit_id} onChange={(v) => set("unit_id", v)} /></Field>}
      {op.op_type === "move_unit" && <>
        {(["admin_parent_id", "financial_parent_id", "oversight_parent_id"] as const).map((k, i) => (
          <Field key={k} label={[t("rel_admin"), t("rel_financial"), t("rel_oversight")][i]}>
            <select value={k in p ? String(p[k] ?? "null") : ""} onChange={(e) => { const v = e.target.value; const np = { ...p }; if (v === "") delete np[k]; else np[k] = v === "null" ? null : Number(v); onChange({ ...op, params: np }); }}>
              <option value="">({t("no")})</option><option value="null">∅</option>
              {units.filter((u) => !u.restricted && u.status === "active").map((u) => <option key={u.id} value={u.id}>{u.code}</option>)}
            </select></Field>))}</>}
      {op.op_type === "detach_to_head" && <label className="check"><input type="checkbox" checked={!!p.financial_too} onChange={(e) => set("financial_too", e.target.checked)} />{t("rel_financial")}</label>}
      {op.op_type === "rename_unit" && <>{text("name_ar", "name_ar")}{text("name_en", "name_en")}</>}
      {op.op_type === "archive_unit" && <Field label={t("target")}><UnitSelect units={units} value={p.successor_id} onChange={(v) => set("successor_id", v)} /></Field>}
      {op.op_type === "create_unit" && <>{text("code", "code")}<Field label="type">{typeSel("type_key")}</Field>{text("name_ar", "name_ar")}{text("name_en", "name_en")}
        <Field label={t("parent")}><UnitSelect units={units} value={p.admin_parent_id} onChange={(v) => set("admin_parent_id", v)} /></Field>{text("mandate", t("mandate"))}</>}
      {op.op_type === "convert_to_authority" && <><Field label="type">{typeSel("type_key", ["authority", "independent"])}</Field>
        <Field label="independence"><select value={p.independence ?? "none"} onChange={(e) => set("independence", e.target.value)}><option>none</option><option>oversight</option></select></Field></>}
      {op.op_type === "convert_to_company" && <>
        <Field label="name_ar"><input value={p.company?.name_ar ?? ""} onChange={(e) => set("company", { ...p.company, name_ar: e.target.value })} /></Field>
        <Field label="name_en"><input value={p.company?.name_en ?? ""} onChange={(e) => set("company", { ...p.company, name_en: e.target.value })} /></Field>
        <Field label="ownership %"><input type="number" min={0} max={100} value={p.company?.ownership_pct ?? 100} onChange={(e) => set("company", { ...p.company, ownership_pct: Number(e.target.value) })} /></Field>
        <label className="check"><input type="checkbox" checked={p.transfer_staff !== false} onChange={(e) => set("transfer_staff", e.target.checked)} />transfer staff</label></>}
      {op.op_type === "split_unit" && <div className="span2 stack">
        {(p.new_units ?? []).map((part: any, i: number) => (
          <div key={i} className="grid g4">
            {(["code", "name_ar", "name_en"] as const).map((k) => <input key={k} placeholder={k} value={part[k] ?? ""} onChange={(e) => { const nu = [...p.new_units]; nu[i] = { ...part, [k]: e.target.value }; set("new_units", nu); }} />)}
            <input type="number" step="0.05" min={0} max={1} placeholder="share" value={part.share ?? ""} onChange={(e) => { const nu = [...p.new_units]; nu[i] = { ...part, share: Number(e.target.value) }; set("new_units", nu); }} />
          </div>))}
        <div className="row"><button type="button" className="btn sm" onClick={() => set("new_units", [...(p.new_units ?? []), { share: 0.5 }])}><Plus size={14} /></button>
          <label className="check small"><input type="checkbox" checked={!!p.keep_original} onChange={(e) => set("keep_original", e.target.checked)} />keep original</label></div>
      </div>}
    </fieldset>
  );
}

function ImpactReport({ r }: { r: any }) {
  const { t, fmtMoney, fmtNum } = useI18n();
  if (!r || typeof r !== "object") return null;
  const problems = Array.isArray(r.problems) ? r.problems : [];
  if (r.ok === false) return <div className="notice bad"><strong>{t("problems")}:</strong>{problems.length
    ? <ul style={{ margin: "6px 0 0" }}>{problems.map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>
    : <p>{t("report_details_unavailable")}</p>}</div>;
  const s = r.summary;
  if (!s || typeof s !== "object") return <div className="notice bad">{t("report_details_unavailable")}</div>;
  const warnings = Array.isArray(r.warnings) ? r.warnings : [];
  const budgetTransfers = Array.isArray(r.budget_transfers) ? r.budget_transfers : [];
  const recordsReassigned = s.records_reassigned && typeof s.records_reassigned === "object" && !Array.isArray(s.records_reassigned)
    ? s.records_reassigned : {};
  const invariants = r.invariants && typeof r.invariants === "object" ? r.invariants : {};
  return (
    <div className="stack">
      <div className="grid g4">
        <Kpi label={t("budget_moved")} value={fmtMoney(s.budget_amount_transferred ?? 0)} sub={`${s.budget_lines_transferred ?? 0} lines`} />
        <Kpi label={t("employees_moved")} value={fmtNum(s.employees_moved ?? 0)} sub={`${s.positions_moved ?? 0} positions`} />
        <Kpi label={t("assignments_changed")} value={fmtNum(s.assignments_changed ?? 0)} />
        <Kpi label={t("units")} value={<span className="row" style={{ gap: 14 }}><span style={{ color: "var(--ok)" }}>+{s.units_created ?? 0}</span><span style={{ color: "var(--bad)" }}>−{s.units_archived ?? 0}</span></span>}
          sub={s.companies_created ? `+${s.companies_created} company` : undefined} />
      </div>
      <div className="row">
        <Badge tone={invariants.budget_preserved ? "ok" : "bad"}>{invariants.budget_preserved ? <CheckCircle2 size={13} /> : <XCircle size={13} />} {t("budget_preserved")}</Badge>
        <Badge tone={invariants.employee_records_preserved ? "ok" : "bad"}>{t("records_preserved")}</Badge>
        {Object.entries(recordsReassigned).map(([k, v]) => <Badge key={k}>{k}: {String(v)}</Badge>)}
      </div>
      {warnings.length > 0 && <div className="notice warn"><strong>{t("warnings")}</strong><ul style={{ margin: "6px 0 0" }}>{warnings.map((w: string, i: number) => <li key={i}>{w}</li>)}</ul></div>}
      {budgetTransfers.length > 0 && <Table rows={budgetTransfers} cols={[
        { key: "year", label: t("year") }, { key: "category", label: t("category") },
        { key: "f", label: "←", render: (x: any) => x.from_unit }, { key: "to", label: "→", render: (x: any) => x.to_unit },
        { key: "amount", label: t("budget_moved"), num: true, render: (x: any) => fmtMoney(x.amount) }]} />}
    </div>
  );
}

export function PlanEditor() {
  const { t, fmtDate } = useI18n();
  const { me, can } = useAuth();
  const isGovernor = me?.grants.some((g) => g.role === "governor" && !g.delegated) ?? false;
  const { id } = useParams();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const { units } = useUnits();
  const isNew = id === "new";
  const loaded = useApi<any>(isNew ? null : `/api/restructuring/plans/${id}`);
  const [title, setTitle] = useState("");
  const [just, setJust] = useState("");
  const [ops, setOps] = useState<Op[]>([]);
  const [preview, setPreview] = useState<any>(null);
  const [note, setNote] = useState("");
  const a = useAction();
  useEffect(() => {
    if (loaded.data) { setTitle(loaded.data.title); setJust(loaded.data.justification); setOps(Array.isArray(loaded.data.operations) ? loaded.data.operations : []); setPreview(loaded.data.result ?? loaded.data.preview); }
    else if (isNew && sp.get("unit")) setOps([{ op_type: "merge_units", params: { source_ids: [Number(sp.get("unit"))] } }]);
  }, [loaded.data, isNew, sp]);
  const plan = loaded.data;
  const editable = isNew || (plan?.status === "draft" && plan?.created_by === me?.user.id);
  const save = async () => {
    const body = { title, justification: just, operations: ops };
    if (isNew) { const p = await api("/api/restructuring/plans", { body }); nav(`/restructuring/${p.id}`, { replace: true }); return p; }
    return api(`/api/restructuring/plans/${id}`, { method: "PUT", body });
  };
  const act = (path: string, body?: unknown) => a.run(async () => {
    if (editable && !isNew) await save();
    const r = await api(`/api/restructuring/plans/${id}/${path}`, { method: "POST", body });
    if (path === "preview") setPreview(r); else { loaded.reload(); if (path === "execute") invalidateUnits(); }
  });
  return (
    <>
      <PageHeader title={<><GitMerge size={20} /> {isNew ? t("new_plan") : plan?.ref}</>} sub={plan && <span className="row"><StatusBadge status={plan.status} /><span className="small faint">{fmtDate(plan.created_at)}</span>{plan.source !== "manual" && <Badge>{plan.source}</Badge>}</span>} />
      <Loader state={isNew ? { loading: false, error: null, reload: () => undefined } : loaded}>
        <div className="grid" style={{ gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)" }}>
          <Card title={t("operations")}>
            <div className="stack">
              <Field label={t("title")}><input value={title} disabled={!editable} onChange={(e) => setTitle(e.target.value)} /></Field>
              <Field label={t("justification")}><textarea value={just} disabled={!editable} onChange={(e) => setJust(e.target.value)} /></Field>
              {ops.map((op, i) => (
                <div key={i} className="card" style={{ background: "var(--surface-2)", boxShadow: "none" }}>
                  <div className="row spread" style={{ marginBottom: 8 }}>
                    <select value={op.op_type} disabled={!editable} style={{ width: "auto" }} onChange={(e) => { const n = [...ops]; n[i] = { op_type: e.target.value, params: {} }; setOps(n); }}>
                      {OPS.map((o) => <option key={o} value={o}>{i + 1}. {t(`op_${o}`)}</option>)}</select>
                    {editable && <button className="btn ghost sm danger" onClick={() => setOps(ops.filter((_, k) => k !== i))}><Trash2 size={15} /></button>}
                  </div>
                  <OpEditor op={op} units={units} readOnly={!editable} onChange={(o) => { const n = [...ops]; n[i] = o; setOps(n); }} />
                </div>))}
              {editable && <button className="btn" onClick={() => setOps([...ops, { op_type: "merge_units", params: {} }])}><Plus size={15} />{t("add_operation")}</button>}
              <ErrorNote error={a.error} />
              <div className="row">
                {editable && <button className="btn" disabled={a.busy} onClick={() => a.run(save).then(() => loaded.reload())}>{t("save")}</button>}
                {!isNew && plan?.status !== "executed" && <button className="btn" disabled={a.busy} onClick={() => act("preview")}>{t("preview")}</button>}
                {!isNew && editable && <button className="btn primary" disabled={a.busy} onClick={() => act("submit")}>{t("submit")}</button>}
              </div>
              {plan?.status === "submitted" && can("org.restructure.approve") && isGovernor && (
                <div className="stack"><Field label={t("note")}><input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                  <div className="row"><button className="btn primary" disabled={a.busy || note.length < 3} onClick={() => act("approve", { note })}>{t("approve")}</button>
                    {plan.created_by !== me?.user.id && <button className="btn danger" disabled={a.busy || note.length < 3} onClick={() => act("reject", { note })}>{t("reject")}</button>}
                    <button className="btn" disabled={a.busy || note.length < 3} onClick={() => act("return", { note })}>{t("return_draft")}</button></div></div>)}
              {plan?.status === "approved" && can("org.restructure.execute") && <button className="btn primary" disabled={a.busy} onClick={() => act("execute")}>{t("execute")}</button>}
              {plan?.approval_note && <div className="small muted">{t("note")}: {plan.approval_note}</div>}
            </div>
          </Card>
          <Card title={plan?.status === "executed" ? t("details") : t("impact")}>
            {preview ? <ImpactReport r={preview} /> : <div className="empty">{t("preview")} …</div>}
          </Card>
        </div>
      </Loader>
    </>
  );
}
