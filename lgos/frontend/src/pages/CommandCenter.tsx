import { useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { GripVertical } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { AlertTriangle, CheckCircle2, ClipboardCheck, Gauge, Lightbulb, MapPinned, Siren, TrendingUp } from "lucide-react";
import { BarChart, LineChart } from "../charts";
import { useI18n } from "../i18n";
import { Badge, Card, Kpi, Loader, PageHeader, Progress, StatusBadge, Table, useApi } from "../ui";

export default function CommandCenter() {
  const { t, name, fmtMoney, fmtPct, fmtNum, fmtDate, locale } = useI18n();
  const nav = useNavigate();
  const s = useApi<any>("/api/dashboard/executive");
  const d = s.data;
  const has = (sec: string) => d?.sections.includes(sec);
  const months = (iso: string) => new Date(iso).toLocaleDateString(locale === "ar" ? "ar-SA-u-ca-gregory-nu-latn" : "en-GB", { month: "short" });

    const blocks: Record<string, ReactNode> = d ? {
      insights: (<>
            <div className="grid g2">
              <Card title={t("insights")} icon={<Lightbulb size={17} />}>
                {d.insights.length ? (
                  <div className="list">
                    {d.insights.map((x: any, i: number) => (
                      <a key={i} href={x.link} className="row" style={{ color: "inherit", flexWrap: "nowrap", alignItems: "flex-start" }}>
                        <span className={`dot`} style={{ marginTop: 7, background: x.severity === "high" ? "var(--bad)" : x.severity === "medium" ? "var(--warn)" : "var(--info)" }} />
                        <span>{locale === "ar" ? x.ar : x.en}</span>
                      </a>
                    ))}
                  </div>
                ) : <div className="empty">{t("empty")}</div>}
              </Card>
              <Card title={t("approvals")} icon={<ClipboardCheck size={17} />}>
                {d.approvals?.length ? (
                  <div className="list">
                    {d.approvals.map((a: any) => (
                      <a key={a.type + a.id} href={a.link} className="row spread" style={{ color: "inherit" }}>
                        <span><Badge tone="info">{a.ref}</Badge> {a.title}</span>
                        <span className="small faint">{fmtDate(a.since)}</span>
                      </a>
                    ))}
                  </div>
                ) : <div className="empty"><CheckCircle2 size={18} /> {t("empty")}</div>}
              </Card>
            </div>
      </>),
      performance: (<>
            {has("performance") && (
              <Card title={t("performance")} icon={<Gauge size={17} />}>
                <Table rows={d.performance} onRow={(r: any) => nav(r.link)} cols={[
                  { key: "name", label: t("unit"), render: (r: any) => <span style={{ fontWeight: 500 }}>{name(r)}</span>, sort: (r: any) => name(r) },
                  { key: "score", label: t("score"), num: true, sort: (r: any) => r.score, render: (r: any) => r.score === null ? "–" :
                    <Badge tone={r.score >= 75 ? "ok" : r.score >= 60 ? "warn" : "bad"}>{r.score}</Badge> },
                  { key: "sla", label: t("sla"), num: true, sort: (r: any) => r.sla, render: (r: any) => fmtPct(r.sla) },
                  { key: "satisfaction", label: t("satisfaction"), num: true, sort: (r: any) => r.satisfaction, render: (r: any) => r.satisfaction ? `${fmtNum(r.satisfaction, 1)}/5` : "–" },
                  { key: "execution", label: t("execution"), num: true, sort: (r: any) => r.execution, render: (r: any) => fmtPct(r.execution) },
                  { key: "delayed_projects", label: t("delayed"), num: true, sort: (r: any) => r.delayed_projects, render: (r: any) => r.projects === undefined ? "–" : `${r.delayed_projects}/${r.projects}` },
                  { key: "overdue_requests", label: t("overdue_col"), num: true, sort: (r: any) => r.overdue_requests, render: (r: any) => fmtNum(r.overdue_requests) },
                  { key: "headcount", label: t("headcount"), num: true, sort: (r: any) => r.headcount, render: (r: any) => fmtNum(r.headcount) },
                ]} />
              </Card>
            )}
      </>),
      trends: (<>
            <div className="grid g2">
              {has("services") && (
                <Card title={t("service_trend")} icon={<TrendingUp size={17} />} actions={<a className="small" href="/ops?layer=requests">{t("open_link")}</a>}>
                  <LineChart yMin={0} yMax={1} format={(v) => fmtPct(v)} series={[
                    { name: t("sla"), color: "var(--chart-1)", points: d.services.trend.map((m: any) => ({ label: months(m.month), value: m.sla })) },
                    { name: t("satisfaction"), color: "var(--chart-2)", points: d.services.trend.map((m: any) => ({ label: months(m.month), value: m.satisfaction === null ? null : m.satisfaction / 5 })) },
                  ]} />
                  <div className="row small muted"><span className="dot" style={{ background: "var(--chart-1)" }} />{t("sla")}<span className="dot" style={{ background: "var(--chart-2)" }} />{t("satisfaction")} (÷5)</div>
                </Card>
              )}
              {has("finance") && (
                <Card title={t("monthly_spend")} actions={<span className="small muted num">{t("allocated")}: {fmtMoney(d.finance.allocated)} · {t("spent")}: {fmtMoney(d.finance.spent)}</span>}>
                  <BarChart format={(v) => fmtMoney(v)} data={d.finance.monthly_spend.map((m: any) => ({ label: months(m.month), value: m.amount }))} />
                  {d.finance.revenue_planned !== undefined && (
                    <div className="stack" style={{ gap: 4, marginTop: 6 }}>
                      <div className="row spread small"><span>{t("revenue")}</span><span className="num">{fmtMoney(d.finance.revenue_actual)} / {fmtMoney(d.finance.revenue_planned)}</span></div>
                      <Progress value={(d.finance.revenue_actual / d.finance.revenue_planned) * 100} marker={d.finance.expected_execution * 100} />
                    </div>
                  )}
                </Card>
              )}
            </div>
      </>),
      projects: (<>
            <div className="grid g2">
              {has("projects") && (
                <Card title={t("strategic_projects")} actions={<a className="small" href="/projects">{t("open_link")}</a>}>
                  <div className="list">
                    {d.projects.strategic.map((p: any) => (
                      <a key={p.id} href={p.link} style={{ color: "inherit" }} className="stack">
                        <div className="row spread"><span style={{ fontWeight: 500 }}>{name(p)}</span>
                          <span className="small num">{fmtNum(p.progress)}% <span className="faint">/ {fmtNum(p.planned_progress)}%</span></span></div>
                        <Progress value={p.progress} marker={p.planned_progress} tone={p.planned_progress - p.progress >= 10 ? "var(--warn)" : undefined} />
                      </a>
                    ))}
                  </div>
                </Card>
              )}
              {has("risks") && (
                <Card title={t("incidents")} icon={<Siren size={17} />} actions={<a className="small" href="/ops">{t("open_link")}</a>}>
                  {d.risks.incidents.length ? <div className="list">{d.risks.incidents.map((i: any) => (
                    <a key={i.id} href={i.link} className="row spread" style={{ color: "inherit" }}>
                      <span><AlertTriangle size={15} className={`sev-${i.severity}`} /> {i.title}</span>
                      <StatusBadge status={i.status} />
                    </a>))}</div> : <div className="empty">{t("empty")}</div>}
                </Card>
              )}
            </div>
      </>),
      directives: (<>
            <div className="grid g2">
              {has("directives") && (
                <Card title={t("directives")} actions={<a className="small" href="/memory?tab=directives">{t("open_link")}</a>}>
                  <div className="row small muted" style={{ marginBottom: 8 }}>
                    <Badge tone="warn">{t("overdue")}: {d.directives.overdue}</Badge><Badge>{d.directives.open} open</Badge>
                    <Badge tone="ok">{d.directives.done_on_time}/{d.directives.done} on time</Badge>
                  </div>
                  <div className="list">{d.directives.overdue_list.map((x: any) => (
                    <div key={x.id}><div>{x.text}</div><div className="row small faint"><span>{x.ref}</span><span>{fmtDate(x.due_date)}</span><span>{x.progress}%</span></div></div>
                  ))}</div>
                  {d.directives.decisions_due_for_review.length > 0 && <>
                    <h3 style={{ marginTop: 12 }}>{t("review_due")}</h3>
                    <div className="list">{d.directives.decisions_due_for_review.map((x: any) => <a key={x.id} href={x.link}>{x.ref} – {x.title}</a>)}</div>
                  </>}
                </Card>
              )}
              {d.decisions && (
                <Card title={t("recent_decisions")} actions={<a className="small" href="/memory">{t("open_link")}</a>}>
                  <div className="list">{d.decisions.map((x: any) => (
                    <a key={x.id} href={x.link} style={{ color: "inherit" }}>
                      <div className="row spread"><span style={{ fontWeight: 500 }}>{x.title}</span><span className="small faint">{fmtDate(x.decided_at)}</span></div>
                      <div className="row">{x.outcomes.length ? x.outcomes.map((o: any, i: number) => <StatusBadge key={i} status={o.assessment} />) : <span className="small faint">—</span>}</div>
                    </a>))}</div>
                </Card>
              )}
            </div>
      </>),
      districts: (<>
            {has("districts") && (
              <Card title={t("districts")} icon={<MapPinned size={17} />} actions={<a className="small" href="/ops">{t("open_link")}</a>}>
                <Table rows={d.districts} onRow={(r: any) => nav(r.link)} cols={[
                  { key: "name", label: t("district"), render: (r: any) => name(r), sort: (r: any) => name(r) },
                  { key: "open_requests", label: t("kpi_open_requests"), num: true, sort: (r: any) => r.open_requests ?? 0, render: (r: any) => fmtNum(r.open_requests) },
                  { key: "requests_per_10k", label: "/10k", num: true, sort: (r: any) => r.requests_per_10k ?? 0, render: (r: any) => fmtNum(r.requests_per_10k, 1) },
                  { key: "overdue_requests", label: t("overdue_col"), num: true, sort: (r: any) => r.overdue_requests ?? 0, render: (r: any) => fmtNum(r.overdue_requests) },
                  { key: "open_violations", label: t("layer_violations"), num: true, sort: (r: any) => r.open_violations ?? 0, render: (r: any) => fmtNum(r.open_violations) },
                  { key: "active_projects", label: t("layer_projects"), num: true, sort: (r: any) => r.active_projects ?? 0, render: (r: any) => fmtNum(r.active_projects) },
                  { key: "investment_per_capita", label: locale === "ar" ? "استثمار/فرد" : "Invest./resident", num: true, sort: (r: any) => r.investment_per_capita ?? 0, render: (r: any) => fmtNum(r.investment_per_capita) },
                ]} />
              </Card>
            )}
      </>),
      operations: <OperationsPanel />,
    } : {};

  return (
    <>
      <PageHeader title={t("cc_title")} sub={t("cc_sub")} actions={d && <span className="small faint">{fmtDate(d.as_of)}</span>} />
      <Loader state={s}>
        {d && (
          <>
            <div className="grid g5">
              {has("finance") && <Kpi label={t("kpi_budget_exec")} value={fmtPct(d.finance.execution)} href="/finance"
                sub={`${t("kpi_expected")}: ${fmtPct(d.finance.expected_execution)}`}
                tone={d.finance.execution < d.finance.expected_execution - 0.15 ? "warn" : undefined} />}
              {has("services") && <Kpi label={t("kpi_open_requests")} value={fmtNum(d.services.open)} href="/ops?layer=requests"
                sub={`${fmtNum(d.services.overdue)} ${t("kpi_overdue")}`} tone={d.services.overdue / Math.max(d.services.open, 1) > 0.3 ? "warn" : undefined} />}
              {has("projects") && <Kpi label={t("kpi_delayed_projects")} value={fmtNum(d.projects.delayed)} sub={`${t("of_n")} ${fmtNum(d.projects.active)} ${t("active_n")}`}
                href="/projects?delayed=1" tone={d.projects.delayed > 2 ? "warn" : undefined} />}
              {has("risks") && <Kpi label={t("kpi_active_incidents")} value={fmtNum(d.risks.incidents.length)} href="/ops?layer=incidents"
                tone={d.risks.incidents.some((i: any) => i.severity >= 3) ? "bad" : undefined} />}
              {has("directives") && <Kpi label={t("kpi_overdue_directives")} value={fmtNum(d.directives.overdue)} sub={`${t("of_n")} ${fmtNum(d.directives.open)} ${t("open_n")}`}
                href="/memory?tab=directives" tone={d.directives.overdue ? "warn" : "ok"} />}
            </div>

            <DraggableBlocks blocks={blocks} />
          </>
        )}
      </Loader>
    </>
  );
}

const DEFAULT_ORDER = ["insights", "operations", "performance", "trends", "projects", "directives", "districts"];

/** Sections can be reordered by dragging; the order is saved per user (server-side preference). */
function DraggableBlocks({ blocks }: { blocks: Record<string, ReactNode> }) {
  const { tr } = useI18n();
  const [order, setOrder] = useState<string[]>(DEFAULT_ORDER);
  const [drag, setDrag] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  useEffect(() => { api<any>("/api/dashboard/layout").then((l) => { if (Array.isArray(l?.order)) setOrder([...l.order.filter((k: string) => DEFAULT_ORDER.includes(k)), ...DEFAULT_ORDER.filter((k) => !l.order.includes(k))]); }).catch(() => null); }, []);
  const save = (o: string[]) => { setOrder(o); api("/api/dashboard/layout", { method: "PUT", body: { layout: { order: o } } }).catch(() => null); };
  const drop = (target: string) => {
    if (!drag || drag === target) return;
    const o = order.filter((k) => k !== drag);
    o.splice(o.indexOf(target), 0, drag);
    save(o); setDrag(null); setOver(null);
  };
  return <>{order.filter((k) => blocks[k]).map((k) => (
    <div key={k} className={over === k ? "drag-over" : ""} onDragOver={(e) => { e.preventDefault(); setOver(k); }} onDragLeave={() => setOver(null)} onDrop={() => drop(k)}>
      <div className="row" style={{ justifyContent: "flex-end", marginBottom: -6 }}>
        <span className="drag-handle small" draggable onDragStart={() => setDrag(k)} onDragEnd={() => { setDrag(null); setOver(null); }} title={tr("اسحب لإعادة الترتيب", "Drag to reorder")}><GripVertical size={15} /></span>
      </div>
      <div className="stack">{blocks[k]}</div>
    </div>))}</>;
}

/** Phase-2 operations at a glance: cases, procurement, oversight - each shown only with the matching permission. */
function OperationsPanel() {
  const { tr, fmtNum, fmtMoney } = useI18n();
  const { can, has } = useAuth();
  const cases = useApi<any>(has("workflow") && can("workflow.read") ? "/api/workflow/stats" : null);
  const proc = useApi<any>(has("procurement") && can("procurement.read") ? "/api/procurement/summary" : null);
  const finds = useApi<any[]>(has("oversight") && (can("oversight.respond") || can("oversight.read") || can("oversight.manage")) ? "/api/oversight/findings" : null, { status: "open" });
  if (!cases.data && !proc.data && !finds.data) return null;
  return <div className="grid g4">
    {cases.data && <Kpi label={tr("معاملات متأخرة", "Overdue cases")} value={fmtNum(cases.data.overdue)} sub={`${fmtNum(cases.data.open)} ${tr("مفتوحة", "open")} · ${fmtNum(cases.data.escalated)} ${tr("مصعّدة", "escalated")}`} href="/cases" tone={cases.data.overdue ? "warn" : "ok"} />}
    {proc.data && <Kpi label={tr("الميزانية المتاحة", "Budget available")} value={fmtMoney(proc.data.available)} sub={`${tr("ملتزم", "committed")} ${fmtMoney(proc.data.committed)}`} href="/procurement" />}
    {proc.data && <Kpi label={tr("عقود تنتهي قريباً", "Contracts expiring")} value={fmtNum(proc.data.expiring_60d)} sub={tr("خلال 60 يوماً", "within 60 days")} href="/procurement?tab=contracts" tone={proc.data.expiring_60d ? "warn" : undefined} />}
    {finds.data && <Kpi label={tr("ملاحظات رقابية مفتوحة", "Open audit findings")} value={fmtNum(finds.data.length)} sub={`${fmtNum(finds.data.filter((f) => f.overdue).length)} ${tr("متجاوزة الموعد", "past due")}`} href="/oversight" tone={finds.data.some((f) => f.severity >= 4) ? "bad" : undefined} />}
  </div>;
}
