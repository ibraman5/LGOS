import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useI18n } from "../i18n";
import { BarChart } from "../charts";
import { Badge, Card, Kpi, Loader, PageHeader, Progress, Table, useApi } from "../ui";
import { useUnits } from "../units";

export function Projects() {
  const { t, name, fmtMoney, fmtNum, fmtDate } = useI18n();
  const nav = useNavigate();
  const { byId } = useUnits();
  const [sp] = useSearchParams();
  const [delayed, setDelayed] = useState(sp.get("delayed") === "1");
  const list = useApi<any[]>("/api/projects", { delayed_only: delayed || undefined, unit_id: sp.get("unit") || undefined });
  return (
    <>
      <PageHeader title={t("projects_title")} actions={<label className="check"><input type="checkbox" checked={delayed} onChange={(e) => setDelayed(e.target.checked)} />{t("only_delayed")}</label>} />
      <Card><Loader state={list}><Table rows={list.data ?? []} onRow={(r: any) => nav(`/projects/${r.id}`)} cols={[
        { key: "code", label: "code", render: (r: any) => <span className="num small">{r.code}</span> },
        { key: "n", label: t("title"), render: (r: any) => <span style={{ fontWeight: 500 }}>{name(r)} {r.strategic && <Badge tone="brand">★</Badge>}</span>, sort: (r: any) => name(r) },
        { key: "u", label: t("unit"), render: (r: any) => name(byId.get(r.unit_id)) },
        { key: "progress", label: t("progress"), sort: (r: any) => r.progress, render: (r: any) => <div style={{ minWidth: 120 }}><Progress value={r.progress} marker={r.planned_progress} tone={r.schedule_gap >= 10 ? "var(--warn)" : undefined} /><span className="small num">{fmtNum(r.progress)}% / {fmtNum(r.planned_progress)}%</span></div> },
        { key: "planned_cost", label: t("planned_cost"), num: true, sort: (r: any) => Number(r.planned_cost), render: (r: any) => fmtMoney(r.planned_cost) },
        { key: "cv", label: t("cost_variance"), num: true, sort: (r: any) => r.cost_variance_pct, render: (r: any) => <span style={{ color: r.cost_variance_pct > 5 ? "var(--bad)" : undefined }}>{fmtNum(r.cost_variance_pct, 1)}%</span> },
        { key: "delay", label: t("delay_days"), num: true, sort: (r: any) => r.delay_days, render: (r: any) => r.delay_days ? <Badge tone={r.delay_days > 90 ? "bad" : "warn"}>{r.delay_days}</Badge> : "–" },
        { key: "end", label: t("due_date"), render: (r: any) => fmtDate(r.forecast_end ?? r.planned_end) }]} /></Loader></Card>
    </>
  );
}

export function ProjectDetail() {
  const { id } = useParams();
  const { t, name, fmtMoney, fmtNum, fmtDate } = useI18n();
  const { byId } = useUnits();
  const p = useApi<any>(`/api/projects/${id}`);
  const tl = useApi<any[]>(`/api/memory/timeline/project/${id}`);
  const d = p.data;
  return (
    <Loader state={p}>{d && <>
      <PageHeader title={name(d)} sub={<span className="row"><span className="num">{d.code}</span><a href={`/org/${d.unit_id}`}>{name(byId.get(d.unit_id))}</a>{d.strategic && <Badge tone="brand">strategic</Badge>}<Badge>{d.status}</Badge></span>} />
      <div className="grid g4">
        <Kpi label={t("progress")} value={`${fmtNum(d.progress)}%`} sub={`${t("planned")}: ${fmtNum(d.planned_progress)}%`} tone={d.schedule_gap >= 10 ? "warn" : "ok"} />
        <Kpi label={t("planned_cost")} value={fmtMoney(d.planned_cost)} sub={`${t("actual_cost")}: ${fmtMoney(d.actual_cost)}`} />
        <Kpi label={t("cost_variance")} value={`${fmtNum(d.cost_variance_pct, 1)}%`} tone={d.cost_variance_pct > 5 ? "bad" : undefined} />
        <Kpi label={t("delay_days")} value={fmtNum(d.delay_days)} sub={`${fmtDate(d.planned_end)} → ${fmtDate(d.forecast_end)}`} tone={d.delay_days > 60 ? "warn" : undefined} />
      </div>
      <Card title={t("timeline")}><Loader state={tl}>{tl.data?.length ? <div className="list">{tl.data.map((x, i) => <div key={i}><Badge>{x.kind}</Badge> {x.title} <span className="small faint">{fmtDate(x.at)}</span></div>)}</div> : <div className="empty">{t("empty")}</div>}</Loader></Card>
    </>}</Loader>
  );
}

export function Finance() {
  const { t, name, fmtMoney, fmtPct, locale } = useI18n();
  const { byId } = useUnits(true);
  const [sp] = useSearchParams();
  const s = useApi<any>("/api/finance/summary");
  const line = sp.get("line");
  const lineage = useApi<any[]>(line ? `/api/finance/lines/${line}/lineage` : null);
  const d = s.data;
  const months = (iso: string) => new Date(iso).toLocaleDateString(locale === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB", { month: "short" });
  return (
    <>
      <PageHeader title={t("finance_title")} sub={d && `${t("year")} ${d.year}`} />
      {line && <Card title={t("lineage")}><Loader state={lineage}><Table rows={lineage.data ?? []} cols={[{ key: "line_id", label: "#", num: true }, { key: "unit", label: t("unit"), render: (r: any) => name({ name_ar: r.unit_name_ar, name_en: r.unit_name_en }) },
        { key: "category", label: t("category") }, { key: "allocated", label: t("allocated"), num: true, render: (r: any) => fmtMoney(r.allocated) },
        { key: "transferred_out", label: "→", num: true, render: (r: any) => fmtMoney(r.transferred_out) }, { key: "spent", label: t("spent"), num: true, render: (r: any) => fmtMoney(r.spent) },
        { key: "status", label: t("status"), render: (r: any) => <Badge>{r.status}</Badge> }, { key: "plan_id", label: "plan", render: (r: any) => r.plan_id ? <a href={`/restructuring/${r.plan_id}`}>#{r.plan_id}</a> : "" },
        { key: "closed_reason", label: "", render: (r: any) => <span className="small">{r.closed_reason}</span> }]} /></Loader></Card>}
      <Loader state={s}>{d && <>
        <div className="grid g4">
          <Kpi label={t("allocated")} value={fmtMoney(d.allocated)} />
          <Kpi label={t("spent")} value={fmtMoney(d.spent)} />
          <Kpi label={t("execution")} value={fmtPct(d.execution_rate)} />
          <Kpi label={t("revenue")} value={d.revenues.length ? fmtMoney(d.revenues.reduce((a: number, r: any) => a + Number(r.actual), 0)) : "–"} sub={d.revenues.length ? `/ ${fmtMoney(d.revenues.reduce((a: number, r: any) => a + Number(r.planned), 0))}` : undefined} />
        </div>
        {d.excluded_independent_units > 0 && <div className="notice small">{d.source.note}</div>}
        <div className="grid g2">
          <Card title={t("monthly_spend")}><BarChart format={fmtMoney} data={d.monthly_spend.map((m: any) => ({ label: months(m.month), value: Number(m.amount) }))} /></Card>
          <Card title={t("by_category")}><Table rows={d.by_category} cols={[{ key: "category", label: t("category") }, { key: "allocated", label: t("allocated"), num: true, render: (r: any) => fmtMoney(r.allocated) },
            { key: "spent", label: t("spent"), num: true, render: (r: any) => fmtMoney(r.spent) }, { key: "committed", label: "committed", num: true, render: (r: any) => fmtMoney(r.committed) }]} /></Card>
        </div>
        <Card title={t("by_unit")}><Table rows={d.by_unit} cols={[{ key: "u", label: t("unit"), render: (r: any) => byId.get(r.unit_id) ? <a href={`/org/${r.unit_id}`}>{name(byId.get(r.unit_id))}</a> : `#${r.unit_id}`, sort: (r: any) => name(byId.get(r.unit_id)) },
          { key: "allocated", label: t("allocated"), num: true, sort: (r: any) => Number(r.allocated), render: (r: any) => fmtMoney(r.allocated) },
          { key: "spent", label: t("spent"), num: true, sort: (r: any) => Number(r.spent), render: (r: any) => fmtMoney(r.spent) },
          { key: "x", label: t("execution"), num: true, sort: (r: any) => r.execution_rate, render: (r: any) => fmtPct(r.execution_rate) }]} /></Card>
        {d.revenues.length > 0 && <Card title={t("revenue")}><Table rows={d.revenues} cols={[{ key: "source", label: t("source") }, { key: "planned", label: t("planned"), num: true, render: (r: any) => fmtMoney(r.planned) },
          { key: "actual", label: t("actual"), num: true, render: (r: any) => fmtMoney(r.actual) }]} /></Card>}
      </>}</Loader>
    </>
  );
}
