import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, FlaskConical, Plus, Trash2 } from "lucide-react";
import { api } from "../api";
import { LevelBars } from "../charts";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { label, value } from "../labels";
import { Badge, Card, ErrorNote, Field, Loader, PageHeader, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

const LEVELS = ["conservative", "base", "optimistic"] as const;

const LABELS_AR: Record<string, string> = {
  annual_savings_steady_state: "الوفر السنوي بعد اكتمال الانتقال", management_savings: "وفر المناصب الإدارية المتكررة",
  support_synergies: "وفر الخدمات المساندة", one_off_transition_cost: "تكلفة الانتقال لمرة واحدة", net_by_year: "الصافي لكل سنة (3 سنوات)",
  net_3_years: "الصافي خلال 3 سنوات", payback_months: "فترة الاسترداد (أشهر)", duplicate_management_roles: "مناصب إدارية متكررة",
  sla_during_transition: "الالتزام بالمدة أثناء الانتقال", transition_months: "مدة الانتقال (أشهر)", current_direct_cost: "التكلفة المباشرة الحالية",
  contract_or_company_cost: "تكلفة العقد أو الشركة", oversight_cost: "تكلفة الرقابة وإدارة العقد", fee_revenue_lost: "إيرادات رسوم مفقودة",
  annual_net_change: "صافي التغير السنوي", staff_transferring: "موظفون ينتقلون", staff_needing_redeployment: "موظفون يحتاجون إعادة توزيع",
  savings_this_year: "الوفر هذا العام", estimated_sla_after: "الالتزام بالمدة المتوقع بعد التخفيض", sla_change_points: "تغير الالتزام بالمدة (نقاط)",
  future_maintenance_cost: "تكلفة صيانة مؤجلة لاحقاً", annual_cost_full_operation: "التكلفة السنوية عند التشغيل الكامل", one_off_setup: "تكلفة التأسيس",
  first_year_cost: "تكلفة السنة الأولى", net_new_annual_cost: "صافي التكلفة السنوية الجديدة", share_of_total_budget: "نسبة من إجمالي الميزانية",
  months_to_full_operation: "أشهر حتى التشغيل الكامل", units_before: "عدد الوحدات قبل", units_after: "عدد الوحدات بعد", headcount: "الموظفون",
  management_roles_before: "المناصب الإدارية قبل", management_roles_after_base: "المناصب الإدارية بعد (أساسي)", span_of_control_before: "نطاق الإشراف قبل",
  span_of_control_after_base: "نطاق الإشراف بعد", per_unit: "حسب الوحدة", requests_last_12m: "طلبات آخر 12 شهراً", open_requests: "طلبات مفتوحة",
  overdue_requests: "طلبات متأخرة", sla_by_unit: "الالتزام بالمدة حسب الوحدة", satisfaction_by_unit: "الرضا حسب الوحدة", sla_combined_now: "الالتزام بالمدة المجمع حالياً",
  projects_affected: "المشاريع المتأثرة", units_archived: "وحدات تُؤرشف", annual_payroll: "الرواتب السنوية", positions_affected: "مناصب متأثرة", mode: "النمط",
  sla_now: "الالتزام بالمدة حالياً", satisfaction_now: "الرضا حالياً", recommended_contract_sla: "مستوى الخدمة المقترح في العقد", projects_to_reassign: "مشاريع يُعاد إسنادها",
  scope: "النطاق", budget_in_scope: "الميزانية ضمن النطاق", target_cut: "التخفيض المستهدف", uncommitted_available: "غير الملتزم به", feasible_this_year: "ممكن هذا العام",
  cut_by_category: "التخفيض حسب الفئة", payroll_protected: "الرواتب محمية", operations_cut_pct: "نسبة تخفيض التشغيل", projects_deferred: "مشاريع مؤجلة",
  capital_freed_by_deferrals: "مبالغ محررة بالتأجيل", deferred_projects_by_district: "المشاريع المؤجلة حسب الحي", positions: "الوظائف", transfers: "تحويلات", units_added: "وحدات مضافة",
};
export const simLabel = (k: string, locale: string) => (locale === "ar" ? LABELS_AR[k] ?? label(k, locale) : label(k, locale));

export default function Simulator() {
  const { t, name, fmtMoney, locale } = useI18n();
  const { can } = useAuth();
  const nav = useNavigate();
  const kinds = useApi<any[]>("/api/simulator/kinds");
  const saved = useApi<any[]>("/api/simulator/scenarios");
  const { units } = useUnits();
  const [kind, setKind] = useState("merge");
  const [inputs, setInputs] = useState<Record<string, any>>({ unit_ids: [], mode: "corporatize", pct: 0.1, protect_payroll: true, staffing: [{ title: "Head", count: 1, management: true }, { title: "Staff", count: 40 }] });
  const [over, setOver] = useState<Record<string, Record<string, number>>>({});
  const [res, setRes] = useState<any>(null);
  const a = useAction();
  const spec = kinds.data?.find((k) => k.kind === kind);
  const choosable = units.filter((u) => !u.restricted && u.status === "active");
  const buildInputs = () => {
    if (kind === "merge") return { unit_ids: inputs.unit_ids, target_id: inputs.target_id };
    if (kind === "corporatize") return { unit_id: inputs.unit_id, mode: inputs.mode };
    if (kind === "budget_cut") return { pct: Number(inputs.pct), unit_id: inputs.cut_unit || undefined, category: inputs.category || undefined, protect_payroll: inputs.protect_payroll };
    return { name_en: inputs.name_en || "New body", name_ar: inputs.name_ar || "جهة جديدة", staffing: inputs.staffing };
  };
  const run = (save = false) => a.run(async () => {
    const r = await api("/api/simulator/run", { body: { kind, inputs: buildInputs(), assumptions: Object.keys(over).length ? over : undefined, save, title: save ? inputs.title || undefined : undefined } });
    setRes(r);
    if (save) saved.reload();
  });
  const convert = (what: "to-plan" | "to-decision") => a.run(async () => {
    let sid = res.scenario_id;
    if (!sid) { const r = await api("/api/simulator/run", { body: { kind, inputs: buildInputs(), assumptions: Object.keys(over).length ? over : undefined, save: true } }); sid = r.scenario_id; }
    const out = await api(`/api/simulator/scenarios/${sid}/${what}`, { method: "POST" });
    nav(what === "to-plan" ? `/restructuring/${out.plan_id}` : `/memory?decision=${out.decision_id}`);
  });
  const headline = res ? (locale === "ar" ? res.headline.ar : res.headline.en) : null;
  const netKey = useMemo(() => res && (["net_3_years", "annual_net_change", "savings_this_year", "annual_cost_full_operation"].find((k) => k in res.financial.base)), [res]);

  return (
    <>
      <PageHeader title={t("sim_title")} sub={t("sim_sub")} />
      <div className="grid" style={{ gridTemplateColumns: "minmax(300px, 380px) minmax(0, 1fr)" }}>
        <div className="stack">
          <Card title={t("scenario")} icon={<FlaskConical size={17} />}>
            <Loader state={kinds}><div className="stack">
              <Tabs value={kind} onChange={(k) => { setKind(k); setRes(null); setOver({}); }} items={(kinds.data ?? []).map((k) => [k.kind, locale === "ar" ? k.ar : k.en] as [string, string])} />
              {kind === "merge" && <>
                <Field label={t("units")}><select multiple style={{ minHeight: 150 }} value={inputs.unit_ids.map(String)} onChange={(e) => setInputs({ ...inputs, unit_ids: [...e.target.selectedOptions].map((o) => Number(o.value)) })}>
                  {choosable.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
                <Field label={t("target")}><select value={inputs.target_id ?? ""} onChange={(e) => setInputs({ ...inputs, target_id: Number(e.target.value) })}>
                  <option value="">— {t("target")} —</option>{inputs.unit_ids.map((id: number) => <option key={id} value={id}>{name(choosable.find((u) => u.id === id))}</option>)}</select></Field></>}
              {kind === "corporatize" && <>
                <Field label={t("unit")}><select value={inputs.unit_id ?? ""} onChange={(e) => setInputs({ ...inputs, unit_id: Number(e.target.value) })}>
                  <option value="">—</option>{choosable.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
                <Field label={t("mode")}><select value={inputs.mode} onChange={(e) => setInputs({ ...inputs, mode: e.target.value })}><option value="corporatize">{t("corporatize")}</option><option value="outsource">{t("outsource")}</option></select></Field></>}
              {kind === "budget_cut" && <>
                <Field label={`${t("pct")}: ${Math.round(inputs.pct * 100)}%`}><input type="range" min={0.01} max={0.5} step={0.01} value={inputs.pct} onChange={(e) => setInputs({ ...inputs, pct: Number(e.target.value) })} /></Field>
                <Field label={t("unit")}><select value={inputs.cut_unit ?? ""} onChange={(e) => setInputs({ ...inputs, cut_unit: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">{t("whole_government")}</option>{choosable.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
                <Field label={t("category")}><select value={inputs.category ?? ""} onChange={(e) => setInputs({ ...inputs, category: e.target.value })}>
                  <option value="">{t("all")}</option>{["operations", "maintenance", "capital", "programs", "payroll"].map((c) => <option key={c}>{c}</option>)}</select></Field>
                <label className="check"><input type="checkbox" checked={inputs.protect_payroll} onChange={(e) => setInputs({ ...inputs, protect_payroll: e.target.checked })} />{t("protect_payroll")}</label></>}
              {kind === "new_unit" && <>
                <div className="grid g2"><Field label="name_ar"><input value={inputs.name_ar ?? ""} onChange={(e) => setInputs({ ...inputs, name_ar: e.target.value })} /></Field>
                  <Field label="name_en"><input value={inputs.name_en ?? ""} onChange={(e) => setInputs({ ...inputs, name_en: e.target.value })} /></Field></div>
                <div className="small muted">{t("staffing")}</div>
                {inputs.staffing.map((s: any, i: number) => (
                  <div key={i} className="row" style={{ flexWrap: "nowrap" }}>
                    <input value={s.title} onChange={(e) => { const st = [...inputs.staffing]; st[i] = { ...s, title: e.target.value }; setInputs({ ...inputs, staffing: st }); }} />
                    <input type="number" min={1} style={{ width: 80 }} value={s.count} onChange={(e) => { const st = [...inputs.staffing]; st[i] = { ...s, count: Number(e.target.value) }; setInputs({ ...inputs, staffing: st }); }} />
                    <label className="check small"><input type="checkbox" checked={!!s.management} onChange={(e) => { const st = [...inputs.staffing]; st[i] = { ...s, management: e.target.checked }; setInputs({ ...inputs, staffing: st }); }} />mgmt</label>
                    <button className="btn ghost sm" onClick={() => setInputs({ ...inputs, staffing: inputs.staffing.filter((_: any, k: number) => k !== i) })}><Trash2 size={14} /></button>
                  </div>))}
                <button className="btn sm" onClick={() => setInputs({ ...inputs, staffing: [...inputs.staffing, { title: "", count: 1 }] })}><Plus size={14} /></button></>}
              <ErrorNote error={a.error} />
              {kind === "merge" && (!inputs.target_id || !inputs.unit_ids.includes(inputs.target_id)) && inputs.unit_ids.length >= 2 && <div className="notice warn small">{t("target")} ?</div>}
              <button className="btn primary" disabled={a.busy || (kind === "merge" && (inputs.unit_ids.length < 2 || !inputs.unit_ids.includes(inputs.target_id))) || (kind === "corporatize" && !inputs.unit_id)}
                      onClick={() => run(false)} style={{ justifyContent: "center" }}>{t("run")}</button>
            </div></Loader>
          </Card>
          {spec && <Card title={t("assumptions")}>
            <div className="stack" style={{ gap: 10 }}>
              <div className="grid g3 small faint" style={{ gap: 6 }}>{LEVELS.map((l) => <span key={l}>{t(l)}</span>)}</div>
              {spec.assumptions.map((as: any) => (
                <div key={as.key}><div className="small" style={{ fontWeight: 500 }}>{locale === "ar" ? as.ar : as.en}</div>
                  <div className="grid g3" style={{ gap: 6 }}>{LEVELS.map((l) => (
                    <input key={l} type="number" step="any" title={t(l)} aria-label={`${as.key} ${l}`} value={over[as.key]?.[l] ?? as[l]}
                           onChange={(e) => setOver({ ...over, [as.key]: { ...(over[as.key] ?? { conservative: as.conservative, base: as.base, optimistic: as.optimistic }), [l]: Number(e.target.value) } })} />))}</div></div>))}
              {Object.keys(over).length > 0 && <button className="btn sm" onClick={() => setOver({})}>reset</button>}
            </div>
          </Card>}
        </div>
        <div className="stack">
          {!res && <Card><div className="empty">{t("sim_sub")}</div></Card>}
          {res && <>
            <Card>
              <div className="stack">
                <h2 style={{ fontSize: 17 }}>{headline}</h2>
                {netKey && <LevelBars format={fmtMoney} values={LEVELS.map((l) => ({ label: t(l), value: res.financial[l][netKey] }))} />}
                <div className="small faint">{simLabel(netKey, locale)} · {t("year")} {res.fiscal_year} · {res.data_as_of}</div>
                <div className="row">
                  <input placeholder={t("title")} value={inputs.title ?? ""} onChange={(e) => setInputs({ ...inputs, title: e.target.value })} style={{ maxWidth: 280 }} />
                  <button className="btn" disabled={a.busy} onClick={() => run(true)}>{t("save_scenario")}</button>
                  {res.plan_template && can("org.restructure.draft") && <button className="btn primary" disabled={a.busy} onClick={() => convert("to-plan")}>{t("to_plan")}</button>}
                  {can("memory.write") && <button className="btn" disabled={a.busy} onClick={() => convert("to-decision")}>{t("to_decision")}</button>}
                </div>
              </div>
            </Card>
            <Card title={t("financial")}>
              <Table rows={Object.keys(res.financial.base).filter((k) => typeof res.financial.base[k] === "number" || Array.isArray(res.financial.base[k]))}
                cols={[{ key: "k", label: "", render: (k: any) => <span className="small">{simLabel(k, locale)}</span> },
                  ...LEVELS.map((l) => ({ key: l, label: t(l), num: true, render: (k: any) => {
                    const v = res.financial[l][k];
                    if (Array.isArray(v)) return v.map((x: number) => fmtMoney(x)).join(" · ");
                    if (k.includes("sla") || k.includes("share")) return v === null ? "–" : `${Math.round(v * 1000) / 10}%`;
                    if (k.includes("months") || k.includes("roles") || k.includes("staff") || k.includes("points")) return String(v ?? "–");
                    return fmtMoney(v);
                  } }))]} />
            </Card>
            <div className="grid g2">
              <Card title={t("administrative")}><KV obj={res.administrative} /></Card>
              <Card title={t("operational")}><KV obj={res.operational} /></Card>
            </div>
            <Card title={t("risks")} icon={<AlertTriangle size={17} />}>
              <div className="list">{res.risks.map((r: any, i: number) => (
                <div key={i} className="row" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}><Badge tone={r.level === "high" ? "bad" : "warn"}>{r.level}</Badge><span>{locale === "ar" ? r.ar : r.en}</span></div>))}</div>
              <div className="notice" style={{ marginTop: 10 }}>{t("caveat")}: {locale === "ar" ? res.caveats.ar : res.caveats.en}</div>
            </Card>
            <Card title={t("sources")}>
              <Table rows={res.sources} cols={[{ key: "table", label: "table" }, { key: "filter", label: "filter", render: (s: any) => <span className="small">{s.filter}</span> },
                { key: "records", label: "records", num: true, render: (s: any) => Array.isArray(s.records) ? s.records.length : s.records }, { key: "used_for", label: "" }]} />
            </Card>
          </>}
          {saved.data && saved.data.length > 0 && <Card title={t("saved_scenarios")}>
            <div className="list">{saved.data.map((s) => (
              <div key={s.id} className="row spread"><span>{s.title}</span><span className="row">{s.plan_id && <a href={`/restructuring/${s.plan_id}`}>plan</a>}
                {s.decision_id && <a href={`/memory?decision=${s.decision_id}`}>decision</a>}<Badge>{s.kind}</Badge></span></div>))}</div>
          </Card>}
        </div>
      </div>
    </>
  );
}

function KV({ obj }: { obj: Record<string, any> }) {
  const { fmtNum, name, locale } = useI18n();
  const show = (v: any): React.ReactNode => {
    if (v === null || v === undefined) return "–";
    if (typeof v === "number") return fmtNum(v, v < 1 && v > 0 ? 3 : 0);
    if (typeof v === "boolean") return v ? "✓" : "✗";
    if (Array.isArray(v)) return v.length ? <div className="stack" style={{ gap: 2 }}>{v.slice(0, 8).map((x, i) => <span key={i} className="small">{typeof x === "object" ? (x.name_ar ? name(x) : x.code ?? JSON.stringify(x)) : String(x)}{x.progress !== undefined ? ` · ${x.progress}%` : ""}</span>)}</div> : "–";
    if (typeof v === "object") return <span className="small">{Object.entries(v).map(([k, x]) => `${simLabel(k, locale)}: ${typeof x === "number" ? (x < 1 && x > 0 ? `${Math.round(x * 1000) / 10}%` : fmtNum(x)) : value(x, locale)}`).join(" · ")}</span>;
    return value(v, locale);
  };
  return <div className="list">{Object.entries(obj).filter(([k]) => !k.startsWith("note")).map(([k, v]) => (
    <div key={k} className="row spread" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}><span className="small muted">{simLabel(k, locale)}</span><span style={{ textAlign: "end" }}>{show(v)}</span></div>))}</div>;
}
