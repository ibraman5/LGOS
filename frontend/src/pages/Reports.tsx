import { useState } from "react";
import { Download, FileSpreadsheet, FileText, Sheet } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { label, value } from "../labels";
import { Badge, Card, ErrorNote, Loader, PageHeader, Table, useAction, useApi } from "../ui";

export default function Reports() {
  const { tr, name, fmtDate, fmtMoney, fmtPct, locale } = useI18n();
  const { can } = useAuth();
  const cat = useApi<any[]>("/api/reports");
  const [key, setKey] = useState<string | null>(null);
  const data = useApi<any>(key ? `/api/reports/${key}/data` : null);
  const sched = useApi<any[]>(can("reports.schedule") ? "/api/reports/schedules/mine" : null);
  const gen = useApi<any[]>("/api/reports/generated/mine");
  const act = useAction();
  const r = cat.data?.find((x) => x.key === key);
  const cell = (c: any, row: any) => {
    const k = c.key.endsWith("_ar") && locale === "en" && row[c.key.slice(0, -3) + "_en"] !== undefined ? c.key.slice(0, -3) + "_en" : c.key;
    const v = row[k];
    return c.kind === "money" ? fmtMoney(v) : c.kind === "pct" ? fmtPct(v) : c.kind === "date" ? fmtDate(v) : value(v, locale);
  };
  const href = (fmt: string) => `/api/reports/${key}/export?fmt=${fmt}&locale=${locale}`;
  return <>
    <PageHeader title={tr("التقارير", "Reports")} sub={tr("كل تقرير يُبنى بصلاحياتك أنت: ترى فيه ما تراه في الشاشات فقط. يمكن تصديره PDF أو Excel أو CSV أو جدولته.", "Each report runs with your own permissions — you see what you see on screen. Export to PDF, Excel or CSV, or schedule it.")} />
    <div className="grid g4"><Loader state={cat}>{(cat.data ?? []).map((x) => (
      <button key={x.key} className={`svc-card ${key === x.key ? "on" : ""}`} onClick={() => setKey(x.key)} style={key === x.key ? { borderColor: "var(--brand-2)" } : undefined}><b>{name({ name_ar: x.title_ar, name_en: x.title_en })}</b><span className="small faint">{label(x.module, locale)}</span></button>))}</Loader></div>
    {r && <Card title={name({ name_ar: r.title_ar, name_en: r.title_en })} actions={<div className="row">
      <a className="btn sm" href={href("pdf")}><FileText size={15} />PDF</a><a className="btn sm" href={href("xlsx")}><FileSpreadsheet size={15} />Excel</a><a className="btn sm" href={href("csv")}><Sheet size={15} />CSV</a>
      {can("reports.schedule") && <select style={{ width: 170 }} value="" onChange={(e) => e.target.value && act.run(async () => { await api("/api/reports/schedules", { body: { report_key: key, frequency: e.target.value, fmt: "xlsx", locale } }); sched.reload(); })}>
        <option value="">{tr("جدولة…", "Schedule…")}</option><option value="daily">{tr("يومي", "Daily")}</option><option value="weekly">{tr("أسبوعي", "Weekly")}</option><option value="monthly">{tr("شهري", "Monthly")}</option></select>}</div>}>
      <ErrorNote error={act.error} />
      <Loader state={data}>{data.data && <>
        <div className="row small muted" style={{ marginBottom: 8 }}>{Object.entries(data.data.summary).map(([k, v]) => <span key={k}>{label(k, locale)}: <b>{typeof v === "number" && v < 1 && v > 0 ? fmtPct(v) : !isNaN(Number(v)) && Number(v) > 10000 ? fmtMoney(v as any) : String(v ?? "–")}</b></span>)}</div>
        <Table rows={data.data.rows} cols={r.columns.map((c: any) => ({ key: c.key, label: tr(c.ar, c.en), num: ["money", "int", "pct"].includes(c.kind), render: (row: any) => cell(c, row) }))} />
        {data.data.total_rows > data.data.rows.length && <div className="small faint">{tr("المعاينة تعرض أول 500 صف؛ الملف يحتوي الكل.", "Preview shows the first 500 rows; the file has them all.")}</div>}
      </>}</Loader>
    </Card>}
    <div className="grid g2">
      {can("reports.schedule") && <Card title={tr("تقاريري المجدولة", "My scheduled reports")}><Loader state={sched}><Table rows={sched.data ?? []} cols={[{ key: "report_key", label: tr("التقرير", "Report") },
        { key: "frequency", label: tr("التكرار", "Frequency") }, { key: "n", label: tr("التشغيل القادم", "Next run"), render: (x: any) => fmtDate(x.next_run_at) },
        { key: "a", label: "", render: (x: any) => x.active ? <Badge tone="ok">{tr("فعال", "active")}</Badge> : <Badge tone="bad">{x.last_error || tr("متوقف", "stopped")}</Badge> }]} /></Loader></Card>}
      <Card title={tr("ملفات جاهزة", "Generated files")}><Loader state={gen}>{gen.data?.length ? <div className="list">{gen.data.map((g) => <a key={g.id} href={`/api/reports/generated/${g.id}`} className="row spread"><span><Download size={14} /> {g.filename}</span><span className="small faint">{fmtDate(g.created_at)} · {g.rows}</span></a>)}</div> : <div className="empty">—</div>}</Loader></Card>
    </div>
  </>;
}
