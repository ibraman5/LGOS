import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Building2, ChevronDown, ChevronLeft, ChevronRight, Lock, ShieldCheck } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { Badge, Card, ErrorNote, Loader, PageHeader, Table, Tabs, useAction, useApi } from "../ui";
import type { Unit } from "../units";

type Rel = "admin_parent_id" | "financial_parent_id" | "oversight_parent_id";

export default function Org() {
  const { t, name, fmtNum, fmtMoney, dir } = useI18n();
  const { id } = useParams();
  const nav = useNavigate();
  const [rel, setRel] = useState<Rel>("admin_parent_id");
  const [archived, setArchived] = useState(false);
  const list = useApi<Unit[]>("/api/org/units", { include_archived: archived });
  const [collapsed, setCollapsed] = useState<Set<number>>(new Set());
  const children = useMemo(() => {
    const m = new Map<number | null, Unit[]>();
    const ids = new Set(list.data?.map((u) => u.id));
    list.data?.forEach((u) => {
      const p = u[rel] !== null && ids.has(u[rel] as number) ? (u[rel] as number) : null;
      m.set(p, [...(m.get(p) ?? []), u]);
    });
    return m;
  }, [list.data, rel]);
  const Chevron = dir === "rtl" ? ChevronLeft : ChevronRight;

  const render = (pid: number | null, depth: number): React.ReactNode => (children.get(pid) ?? []).map((u) => {
    const kids = children.get(u.id) ?? [];
    const closed = collapsed.has(u.id);
    return (
      <div key={u.id}>
        <div className={`tree-node ${String(u.id) === id ? "sel" : ""}`} style={{ paddingInlineStart: 8 + depth * 18, opacity: u.status === "archived" ? 0.55 : 1 }}
             onClick={() => !u.restricted && nav(`/org/${u.id}`)}>
          <span onClick={(e) => { e.stopPropagation(); setCollapsed((s) => { const n = new Set(s); n.has(u.id) ? n.delete(u.id) : n.add(u.id); return n; }); }}
                style={{ width: 16, display: "inline-flex", visibility: kids.length ? "visible" : "hidden" }}>{closed ? <Chevron size={15} /> : <ChevronDown size={15} />}</span>
          {u.independence !== "none" ? <ShieldCheck size={15} color="var(--gold)" /> : <Building2 size={15} color="var(--text-3)" />}
          <span style={{ fontWeight: depth < 2 ? 500 : 400 }}>{name(u)}</span>
          {u.restricted && <Lock size={13} color="var(--text-3)" />}
          {u.status === "archived" && <Badge>{t("archived")}</Badge>}
          <span style={{ flex: 1 }} />
          {!u.restricted && u.status !== "archived" && <span className="small faint num">{fmtNum(u.employees)} · {fmtMoney(u.budget)}</span>}
        </div>
        {!closed && render(u.id, depth + 1)}
      </div>
    );
  });

  return (
    <>
      <PageHeader title={t("org_title")} actions={<label className="check small"><input type="checkbox" checked={archived} onChange={(e) => setArchived(e.target.checked)} />{t("show_archived")}</label>} />
      <div className="grid" style={{ gridTemplateColumns: "minmax(320px, 1fr) minmax(0, 1.4fr)" }}>
        <Card>
          <Tabs value={rel} onChange={setRel} items={[["admin_parent_id", t("rel_admin")], ["financial_parent_id", t("rel_financial")], ["oversight_parent_id", t("rel_oversight")]]} />
          <Loader state={list}><div className="tree" style={{ marginTop: 8 }}>{render(null, 0)}</div></Loader>
        </Card>
        {id ? <UnitPanel id={Number(id)} /> : <Card><div className="empty">{t("units")}: {list.data?.length ?? "…"}</div></Card>}
      </div>
    </>
  );
}

function UnitPanel({ id }: { id: number }) {
  const { t, name, fmtNum, fmtMoney, fmtDate } = useI18n();
  const { can } = useAuth();
  const nav = useNavigate();
  const [tab, setTab] = useState<"overview" | "positions" | "budget" | "history" | "timeline">("overview");
  const u = useApi<any>(`/api/org/units/${id}`);
  const hist = useApi<any[]>(tab === "history" ? `/api/org/units/${id}/history` : null);
  const tl = useApi<any[]>(tab === "timeline" ? `/api/memory/timeline/org_unit/${id}` : null);
  const a = useAction();
  const handover = () => a.run(async () => { const b = await api(`/api/memory/handover/${id}`, { method: "POST" }); nav(`/memory?tab=handovers&brief=${b.id}`); });
  const d = u.data;
  return (
    <Card>
      <Loader state={u}>{d && <div className="stack">
        <div className="row spread">
          <div><h2 style={{ fontSize: 18 }}>{name(d)}</h2><div className="row small muted"><span>{d.code}</span><span>{name({ name_ar: d.type_name_ar, name_en: d.type_name_en })}</span>
            {d.independence !== "none" && <Badge tone="brand">{t("independent")}: {d.independence}</Badge>}{d.status !== "active" && <Badge>{d.status}</Badge>}</div></div>
          <div className="row">
            {can("memory.write") && <button className="btn sm" disabled={a.busy} onClick={handover}>{t("generate_handover")}</button>}
            {can("org.restructure.draft") && d.status === "active" && <button className="btn sm primary" onClick={() => nav(`/restructuring/new?unit=${d.id}`)}>{t("new_plan")}</button>}
          </div>
        </div>
        <ErrorNote error={a.error} />
        <Tabs value={tab} onChange={setTab} items={[["overview", t("details")], ["positions", t("positions")], ["budget", t("budget_lines")], ["history", t("history")], ["timeline", t("timeline")]]} />
        {tab === "overview" && <>
          <div className="grid g4">
            <div className="kpi"><span className="label">{t("headcount")}</span><span className="value num">{fmtNum(d.employees)}</span></div>
            <div className="kpi"><span className="label">{t("allocated")}</span><span className="value num">{fmtMoney(d.budget)}</span></div>
            <div className="kpi"><span className="label">{t("kpi_open_requests")}</span><span className="value num">{fmtNum(d.open_requests)}</span></div>
            <div className="kpi"><span className="label">{t("layer_projects")}</span><span className="value num">{fmtNum(d.projects)}</span></div>
          </div>
          {d.mandate && <div><div className="small muted">{t("mandate")}</div>{d.mandate}</div>}
          <div className="grid g3">
            {(["admin_parent", "financial_parent", "oversight_parent"] as const).map((k, i) => (
              <div key={k}><div className="small muted">{[t("rel_admin"), t("rel_financial"), t("rel_oversight")][i]}</div>
                {d[k] ? <a href={`/org/${d[k].id}`}>{name(d[k])}</a> : <span className="faint">—</span>}</div>))}
          </div>
          {d.successor_unit && <div className="notice">→ <a href={`/org/${d.successor_unit.id}`}>{name(d.successor_unit)}</a></div>}
          {d.children.length > 0 && <div><div className="small muted">{t("children")}</div><div className="row">{d.children.map((c: any) => <a key={c.id} className="badge" href={`/org/${c.id}`}>{name(c)}</a>)}</div></div>}
        </>}
        {tab === "positions" && (d.positions ? <Table rows={d.positions} cols={[
          { key: "t", label: t("title"), render: (r: any) => name({ name_ar: r.title_ar, name_en: r.title_en }) },
          { key: "grade", label: "grade" },
          { key: "m", label: "", render: (r: any) => r.is_head ? <Badge tone="brand">{t("unit_head")}</Badge> : r.is_management ? <Badge>mgmt</Badge> : null },
          { key: "status", label: t("status") }]} /> : <div className="notice">{t("restricted")}</div>)}
        {tab === "budget" && (d.budget_lines ? <Table rows={d.budget_lines} cols={[
          { key: "year", label: t("year") }, { key: "category", label: t("category") },
          { key: "allocated", label: t("allocated"), num: true, render: (r: any) => fmtMoney(r.allocated) },
          { key: "transferred_out", label: "→", num: true, render: (r: any) => Number(r.transferred_out) ? fmtMoney(r.transferred_out) : "" },
          { key: "spent", label: t("spent"), num: true, render: (r: any) => fmtMoney(r.spent) },
          { key: "status", label: t("status"), render: (r: any) => <Badge tone={r.status === "active" ? "ok" : undefined}>{r.status}</Badge> },
          { key: "lin", label: t("lineage"), render: (r: any) => r.source_line_id ? <a href={`/finance?line=${r.id}`}>#{r.source_line_id}</a> : "" }]} /> : <div className="notice">{t("restricted")}</div>)}
        {tab === "history" && <Loader state={hist}><Table rows={hist.data ?? []} cols={[
          { key: "at", label: t("date"), render: (r: any) => fmtDate(r.at) }, { key: "change_type", label: t("details") },
          { key: "plan", label: "", render: (r: any) => r.plan_id ? <a href={`/restructuring/${r.plan_id}`}>plan #{r.plan_id}</a> : "" },
          { key: "justification", label: t("justification"), render: (r: any) => <span className="small">{r.justification}</span> }]} /></Loader>}
        {tab === "timeline" && <Loader state={tl}><div className="list">{(tl.data ?? []).map((x, i) => (
          <div key={i} className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
            <Badge tone={x.kind === "decision" ? "info" : x.kind === "structure" || x.kind === "plan" ? "brand" : x.kind === "outcome" ? "ok" : undefined}>{x.kind}</Badge>
            <div><div style={{ fontWeight: 500 }}>{x.title}</div>{x.detail && <div className="small muted">{x.detail}</div>}<div className="small faint">{fmtDate(x.at)}</div></div>
          </div>))}</div></Loader>}
      </div>}</Loader>
    </Card>
  );
}
