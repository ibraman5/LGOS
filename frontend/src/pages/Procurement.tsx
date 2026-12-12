import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { SV } from "../labels";
import { Badge, Card, ErrorNote, Field, Kpi, Loader, Modal, PageHeader, Progress, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

export default function Procurement() {
  const { tr, fmtMoney, fmtNum } = useI18n();
  const [sp] = useSearchParams();
  const [tab, setTab] = useState(sp.get("tab") || "contracts");
  const s = useApi<any>("/api/procurement/summary");
  return <>
    <PageHeader title={tr("المشتريات والعقود والأصول", "Procurement, contracts & assets")} sub={tr("كل طلب شراء يحجز مبلغه من الميزانية عند اعتماده، والمستخلصات تستهلك الحجز. من أفصح عن مصلحة مع مورد لا يستطيع الترسية عليه أو الصرف له.", "An approved purchase reserves its budget; payments consume the reservation. Anyone who declared an interest in a vendor cannot award to it or pay it.")} />
    <Loader state={s}>{s.data && <div className="grid g5">
      <Kpi label={tr("المتاح", "Available")} value={fmtMoney(s.data.available)} sub={`${tr("من", "of")} ${fmtMoney(s.data.allocated)}`} />
      <Kpi label={tr("الملتزم به", "Committed")} value={fmtMoney(s.data.committed)} />
      <Kpi label={tr("عقود سارية", "Active contracts")} value={fmtNum(s.data.active_contracts)} sub={fmtMoney(s.data.active_contract_value)} />
      <Kpi label={tr("تنتهي خلال 60 يوماً", "Expiring ≤60 days")} value={fmtNum(s.data.expiring_60d)} tone={s.data.expiring_60d ? "warn" : undefined} href="/procurement?tab=contracts" />
      <Kpi label={tr("طلبات بانتظار الاعتماد", "Requests pending")} value={fmtNum(s.data.pending_requests)} sub={`${fmtNum(s.data.open_tenders)} ${tr("منافسة مفتوحة", "open tenders")}`} />
    </div>}</Loader>
    <Tabs value={tab} onChange={setTab} items={[["contracts", tr("العقود", "Contracts")], ["requests", tr("طلبات الشراء", "Purchase requests")], ["tenders", tr("المنافسات", "Tenders")], ["assets", tr("الأصول", "Assets")], ["vendors", tr("الموردون", "Vendors")]]} />
    {tab === "contracts" && <Contracts />}{tab === "requests" && <Requests onChange={s.reload} />}{tab === "tenders" && <Tenders />}{tab === "assets" && <Assets />}{tab === "vendors" && <Vendors />}
  </>;
}

function Contracts() {
  const { tr, name, fmtMoney, fmtDate } = useI18n();
  const { byId } = useUnits();
  const { can } = useAuth();
  const list = useApi<any[]>("/api/procurement/contracts");
  const [pay, setPay] = useState<any>(null);
  const act = useAction();
  return <Card><Loader state={list}><Table rows={list.data ?? []} cols={[
    { key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> }, { key: "t", label: tr("العقد", "Contract"), render: (r: any) => <b>{r.title}</b> },
    { key: "v", label: tr("المورد", "Vendor"), render: (r: any) => name(r.vendor) }, { key: "u", label: tr("الجهة", "Unit"), render: (r: any) => name(byId.get(r.unit_id)) },
    { key: "val", label: tr("القيمة", "Value"), num: true, sort: (r: any) => Number(r.value), render: (r: any) => fmtMoney(r.value) },
    { key: "p", label: tr("المصروف / المدة", "Paid / time"), render: (r: any) => <div style={{ minWidth: 130 }}><Progress value={r.paid_pct} marker={r.elapsed_pct} /><span className="small">{r.paid_pct}% / {r.elapsed_pct}%</span></div> },
    { key: "end", label: tr("الانتهاء", "Ends"), render: (r: any) => <span style={{ color: r.expiring_soon ? "var(--warn)" : undefined }}>{fmtDate(r.end_date)}</span> },
    { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "active" ? "info" : "ok"}><SV v={r.status} /></Badge> },
    { key: "x", label: "", render: (r: any) => can("contracts.manage") && r.status === "active" ? <button className="btn sm" onClick={() => setPay({ id: r.id, amount: "", invoice_ref: "", paid_on: new Date().toISOString().slice(0, 10) })}>{tr("مستخلص", "Payment")}</button> : null }]} /></Loader>
    {pay && <Modal title={tr("تسجيل مستخلص", "Record payment")} onClose={() => setPay(null)} footer={<button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { await api(`/api/procurement/contracts/${pay.id}/payments`, { body: pay }); setPay(null); list.reload(); })}>{tr("حفظ", "Save")}</button>}>
      <div className="grid g3"><Field label={tr("المبلغ", "Amount")}><input value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} /></Field>
        <Field label={tr("رقم الفاتورة", "Invoice")}><input value={pay.invoice_ref} onChange={(e) => setPay({ ...pay, invoice_ref: e.target.value })} /></Field>
        <Field label={tr("التاريخ", "Date")}><input type="date" value={pay.paid_on} onChange={(e) => setPay({ ...pay, paid_on: e.target.value })} /></Field></div><ErrorNote error={act.error} /></Modal>}
  </Card>;
}

function Requests({ onChange }: { onChange: () => void }) {
  const { tr, name, fmtMoney, fmtDate } = useI18n();
  const { byId, units } = useUnits();
  const { can, me } = useAuth();
  const list = useApi<any[]>("/api/procurement/requests");
  const [f, setF] = useState<any>(null);
  const lines = useApi<any[]>(f?.unit_id ? "/api/procurement/lines" : null, { unit_id: f?.unit_id });
  const act = useAction();
  const decide = (id: number, approve: boolean) => act.run(async () => { await api(`/api/procurement/requests/${id}/decide`, { body: { approve, note: approve ? null : "Not justified at this time" } }); list.reload(); onChange(); });
  return <Card actions={can("procurement.request") && <button className="btn primary sm" onClick={() => setF({ method: "open_tender" })}>{tr("طلب شراء", "New request")}</button>}>
    <ErrorNote error={act.error} />
    <Loader state={list}><Table rows={list.data ?? []} cols={[{ key: "ref", label: tr("الرقم", "Ref"), render: (r: any) => <span className="num small">{r.ref}</span> },
      { key: "t", label: tr("الموضوع", "Title"), render: (r: any) => r.title }, { key: "u", label: tr("الجهة", "Unit"), render: (r: any) => name(byId.get(r.unit_id)) },
      { key: "a", label: tr("التقدير", "Estimate"), num: true, render: (r: any) => fmtMoney(r.estimated_amount) }, { key: "d", label: tr("التاريخ", "Date"), render: (r: any) => fmtDate(r.created_at) },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "submitted" ? "warn" : r.status === "rejected" ? "bad" : "info"}><SV v={r.status} /></Badge> },
      { key: "x", label: "", render: (r: any) => r.status === "submitted" && can("procurement.approve") && r.requested_by !== me?.user.id ? <span className="row"><button className="btn sm primary" onClick={() => decide(r.id, true)}>{tr("اعتماد", "Approve")}</button><button className="btn sm" onClick={() => decide(r.id, false)}>{tr("رفض", "Reject")}</button></span> : null }]} /></Loader>
    {f && <Modal title={tr("طلب شراء جديد", "New purchase request")} onClose={() => setF(null)} footer={<button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { await api("/api/procurement/requests", { body: { ...f, unit_id: Number(f.unit_id), budget_line_id: Number(f.budget_line_id) } }); setF(null); list.reload(); onChange(); })}>{tr("رفع الطلب", "Submit")}</button>}>
      <div className="stack"><Field label={tr("الموضوع", "Title")}><input value={f.title ?? ""} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <div className="grid g2"><Field label={tr("الجهة", "Unit")}><select value={f.unit_id ?? ""} onChange={(e) => setF({ ...f, unit_id: e.target.value, budget_line_id: "" })}><option value="">—</option>{units.filter((u) => !u.restricted).map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
          <Field label={tr("بند الميزانية", "Budget line")}><select value={f.budget_line_id ?? ""} onChange={(e) => setF({ ...f, budget_line_id: e.target.value })}><option value="">—</option>{(lines.data ?? []).map((l) => <option key={l.id} value={l.id}>{l.year} · {l.category} · {tr("متاح", "avail.")} {fmtMoney(l.available)}</option>)}</select></Field>
          <Field label={tr("المبلغ التقديري", "Estimated amount")}><input value={f.estimated_amount ?? ""} onChange={(e) => setF({ ...f, estimated_amount: e.target.value })} /></Field>
          <Field label={tr("الطريقة", "Method")}><select value={f.method} onChange={(e) => setF({ ...f, method: e.target.value })}><option value="open_tender">{tr("منافسة عامة", "Open tender")}</option><option value="limited">{tr("محدودة", "Limited")}</option><option value="direct">{tr("مباشر", "Direct")}</option></select></Field></div>
        <ErrorNote error={act.error} /></div></Modal>}
  </Card>;
}

function Tenders() {
  const { tr, name, fmtMoney } = useI18n();
  const { can } = useAuth();
  const list = useApi<any[]>("/api/procurement/tenders");
  const [award, setAward] = useState<any>(null);
  const act = useAction();
  return <div className="stack"><ErrorNote error={act.error} /><Loader state={list}>{(list.data ?? []).filter((t) => t.status !== "awarded" || t.bids.length).map((t) => (
    <Card key={t.id} title={<>{t.title} <span className="num small faint">{t.ref}</span></>} actions={<Badge tone={t.status === "awarded" ? "ok" : "warn"}><SV v={t.status} /></Badge>}>
      <div className="small muted">{tr("وزن السعر", "Price weight")} {Math.round(t.criteria.price_weight * 100)}% · {tr("التقدير", "Estimate")} {fmtMoney(t.estimated_amount)}</div>
      <Table rows={t.bids} cols={[{ key: "v", label: tr("المورد", "Vendor"), render: (b: any) => name(b.vendor) }, { key: "a", label: tr("السعر", "Price"), num: true, render: (b: any) => fmtMoney(b.amount) },
        { key: "t", label: tr("الفني", "Technical"), num: true, render: (b: any) => b.technical_score }, { key: "s", label: tr("الدرجة", "Score"), num: true, render: (b: any) => <b>{b.score ?? "–"}</b> },
        { key: "st", label: "", render: (b: any) => b.status === "won" ? <Badge tone="ok">{tr("فائز", "won")}</Badge> : t.status === "evaluation" && can("procurement.award") ? <button className="btn sm" onClick={() => setAward({ tender: t.id, bid_id: b.id, top: b.id === t.bids[0].id, start_date: new Date().toISOString().slice(0, 10), end_date: `${new Date().getFullYear() + 1}-12-31`, note: "" })}>{tr("ترسية", "Award")}</button> : null }]} />
      {t.status === "open" && (can("procurement.request") || can("procurement.award")) && <button className="btn sm" onClick={() => act.run(async () => { await api(`/api/procurement/tenders/${t.id}/close`, { method: "POST" }); list.reload(); })}>{tr("إغلاق للتقييم", "Close for evaluation")}</button>}
    </Card>))}</Loader>
    {award && <Modal title={tr("ترسية المنافسة", "Award tender")} onClose={() => setAward(null)} footer={<button className="btn primary" disabled={act.busy} onClick={() => act.run(async () => { await api(`/api/procurement/tenders/${award.tender}/award`, { body: { ...award, note: award.note || null } }); setAward(null); list.reload(); })}>{tr("ترسية وإنشاء العقد", "Award and create contract")}</button>}>
      {!award.top && <div className="notice warn">{tr("هذا ليس العرض الأعلى درجة: التبرير المكتوب إلزامي ويُسجَّل في سجل التدقيق.", "This is not the top-ranked bid: a written justification is required and audited.")}</div>}
      <div className="grid g2"><Field label={tr("البداية", "Start")}><input type="date" value={award.start_date} onChange={(e) => setAward({ ...award, start_date: e.target.value })} /></Field><Field label={tr("النهاية", "End")}><input type="date" value={award.end_date} onChange={(e) => setAward({ ...award, end_date: e.target.value })} /></Field></div>
      <textarea value={award.note} onChange={(e) => setAward({ ...award, note: e.target.value })} placeholder={tr("التبرير", "Justification")} /><ErrorNote error={act.error} /></Modal>}
  </div>;
}

function Assets() {
  const { tr, name, fmtMoney, fmtNum, fmtDate } = useI18n();
  const { byId } = useUnits();
  const a = useApi<any>("/api/procurement/assets");
  return <><Loader state={a}>{a.data && <div className="grid g4">{a.data.by_category.map((c: any) => <Kpi key={c.category} label={c.category} value={fmtMoney(c.book_value)} sub={`${fmtNum(c.count)} · ${tr("التكلفة", "cost")} ${fmtMoney(c.cost)}`} />)}</div>}</Loader>
    <Card><Loader state={a}><Table rows={a.data?.items ?? []} cols={[{ key: "code", label: tr("الرمز", "Code"), render: (r: any) => <span className="num small">{r.code}</span> }, { key: "n", label: tr("الأصل", "Asset"), render: (r: any) => <>{name(r)} {r.is_critical && <Badge tone="bad">{tr("حرج", "critical")}</Badge>}</> },
      { key: "u", label: tr("الجهة", "Unit"), render: (r: any) => name(byId.get(r.unit_id)) }, { key: "acq", label: tr("الاقتناء", "Acquired"), render: (r: any) => fmtDate(r.acquired_on) },
      { key: "c", label: tr("التكلفة", "Cost"), num: true, render: (r: any) => fmtMoney(r.cost) }, { key: "b", label: tr("القيمة الدفترية", "Book value"), num: true, sort: (r: any) => Number(r.book_value), render: (r: any) => fmtMoney(r.book_value) },
      { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "maintenance" ? "warn" : undefined}><SV v={r.status} /></Badge> }]} /></Loader></Card></>;
}

function Vendors() {
  const { tr, name } = useI18n();
  const v = useApi<any[]>("/api/procurement/vendors");
  return <Card><Loader state={v}><Table rows={v.data ?? []} cols={[{ key: "n", label: tr("المورد", "Vendor"), render: (r: any) => name(r) }, { key: "registration_no", label: tr("السجل", "Registration") },
    { key: "category", label: tr("الفئة", "Category") }, { key: "rating", label: tr("التقييم", "Rating"), num: true }, { key: "s", label: tr("الحالة", "Status"), render: (r: any) => <Badge tone={r.status === "active" ? "ok" : "bad"}><SV v={r.status} /></Badge> }]} /></Loader></Card>;
}
