import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Activity, Plus, Radio, Siren } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { label, value } from "../labels";
import { esc, LAYER_COLORS, MapView, type LayerData } from "../MapView";
import { Badge, Card, ErrorNote, Field, Kpi, Modal, StatusBadge, useAction, useApi } from "../ui";
import { useUnits } from "../units";

const ALL = ["districts", "requests", "complaints", "projects", "violations", "incidents", "facilities"] as const;
type LayerKey = (typeof ALL)[number];

export default function OpsCenter() {
  const { t, name, fmtNum, fmtDate, locale } = useI18n();
  const { can } = useAuth();
  const { units } = useUnits();
  const [params] = useSearchParams();
  const initial = (params.get("layer") as LayerKey) || null;
  const [on, setOn] = useState<Set<LayerKey>>(new Set(["districts", "incidents", initial ?? "requests"].filter(Boolean) as LayerKey[]));
  const [days, setDays] = useState(90);
  const [district, setDistrict] = useState<string>(params.get("district") || "");
  const [data, setData] = useState<Partial<Record<LayerKey, GeoJSON.FeatureCollection>>>({});
  const [feed, setFeed] = useState<any[]>([]);
  const [live, setLive] = useState(false);
  const [picking, setPicking] = useState<null | { lat?: number; lon?: number }>(null);
  const [incident, setIncident] = useState<any | null>(null);
  const [focus, setFocus] = useState<[number, number] | null>(null);
  const available = useApi<{ key: LayerKey; available: boolean }[]>("/api/ops/layers");
  const summary = useApi<any>("/api/ops/summary");
  const incidents = useApi<any[]>("/api/ops/incidents");
  const districts = useApi<any[]>("/api/ops/districts");

  useEffect(() => {
    const keys = [...on].filter((k) => available.data?.find((a) => a.key === k)?.available ?? k === "districts");
    keys.forEach((k) => {
      api<GeoJSON.FeatureCollection>(`/api/ops/layers/${k}`, { params: { days, district_id: district || undefined } })
        .then((fc) => setData((d) => ({ ...d, [k]: fc }))).catch(() => undefined);
    });
  }, [on, days, district, available.data]);

  useEffect(() => {
    api<any[]>("/api/ops/feed").then(setFeed).catch(() => undefined);
    const es = new EventSource("/api/ops/stream");
    es.onopen = () => setLive(true);
    es.onerror = () => setLive(false);
    es.onmessage = (e) => { const ev = JSON.parse(e.data); setFeed((f) => [...ev, ...f].slice(0, 80)); summary.reload(); };
    return () => es.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const id = params.get("incident");
    if (id) api(`/api/ops/incidents/${id}`).then(setIncident).catch(() => undefined);
  }, [params]);

  const popup = (k: LayerKey) => (f: GeoJSON.Feature) => {
    const p: any = f.properties;
    const title = k === "districts" ? name(p) : k === "requests" || k === "complaints" ? `${esc(p.ref)} – ${esc(locale === "ar" ? p.type_ar : p.type_en)}`
      : k === "projects" ? esc(name(p)) : k === "incidents" ? esc(p.title) : k === "facilities" ? esc(name(p)) : esc(value(p.kind, locale));
    const rows = Object.entries(p).filter(([key, v]) => v !== null && typeof v !== "object" && !["name_ar", "name_en", "id", "type_ar", "type_en", "title"].includes(key)).slice(0, 9)
      .filter(([key]) => !key.endsWith("_id"))
      .map(([key, v]) => `<tr><td style="color:var(--text-3);padding:2px 8px 2px 0">${esc(label(key, locale))}</td><td style="padding:2px 0">${esc(key === "created_at" || key === "started_at" ? fmtDate(String(v)) : value(v, locale))}</td></tr>`).join("");
    const link = k === "projects" ? `<a href="/projects/${p.id}">${t("open_link")}</a>` : k === "incidents" ? `<a href="/ops?incident=${p.id}">${t("open_link")}</a>` : "";
    return `<strong>${title}</strong><table style="font-size:12px;margin-top:4px">${rows}</table>${link}`;
  };

  const layers: LayerData[] = useMemo(() => ALL.filter((k) => on.has(k) && data[k]).map((k) => ({
    key: k, data: data[k]!, popup: popup(k),
    style: (f: GeoJSON.Feature) => {
      const p: any = f.properties;
      if (k === "districts") {
        const load = Math.min((p.requests_per_10k ?? 0) / 40, 1);
        return { color: LAYER_COLORS.districts, weight: 1.5, fillColor: LAYER_COLORS.districts, fillOpacity: 0.05 + load * 0.25 };
      }
      if (k === "incidents") return { color: "#fff", fillColor: LAYER_COLORS.incidents, radius: 6 + p.severity * 2, weight: 2 };
      if (k === "projects") return { color: p.delayed ? "#9a5b00" : LAYER_COLORS.projects, fillColor: p.delayed ? "#e3a64a" : LAYER_COLORS.projects, radius: 7 };
      if (k === "requests") return { color: p.overdue ? "#b3261e" : LAYER_COLORS.requests, fillColor: p.overdue ? "#b3261e" : LAYER_COLORS.requests, radius: 3.5 };
      return { color: LAYER_COLORS[k], fillColor: LAYER_COLORS[k], radius: 4.5 };
    },
  })), [on, data, locale]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (k: LayerKey) => setOn((s) => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n; });
  const sm = summary.data;

  return (
    <>
      <div className="page-h">
        <div><h1>{t("ops_title")}</h1></div>
        <div className="row">
          <span className="row small" style={{ color: live ? "var(--ok)" : "var(--text-3)" }}><Radio size={15} /> {t("live_feed")}</span>
          {can("ops.incident.manage") && <button className="btn primary" onClick={() => setPicking({})}><Plus size={16} />{t("new_incident")}</button>}
        </div>
      </div>
      {sm && <div className="grid g5">
        <Kpi label={t("kpi_active_incidents")} value={fmtNum(sm.active_incidents)} tone={sm.critical_incidents ? "bad" : undefined} sub={`${t("severity")} ≥ 3: ${sm.critical_incidents}`} />
        {sm.open_requests !== undefined && <Kpi label={t("kpi_open_requests")} value={fmtNum(sm.open_requests)} sub={`${fmtNum(sm.overdue_requests)} ${t("kpi_overdue")}`} />}
        {sm.requests_24h !== undefined && <Kpi label={t("requests_24h")} value={fmtNum(sm.requests_24h)} />}
        <Kpi label={t("open_violations")} value={fmtNum(sm.open_violations)} />
        {sm.active_projects !== undefined && <Kpi label={t("kpi_delayed_projects")} value={fmtNum(sm.delayed_projects)} sub={`${t("of_n")} ${fmtNum(sm.active_projects)} ${t("active_n")}`} />}
      </div>}
      <div className="ops-grid">
        <div className="stack">
          <div className="card row" style={{ padding: 10 }}>
            {ALL.map((k) => {
              const ok = available.data?.find((a) => a.key === k)?.available ?? true;
              return <label key={k} className="check small" style={{ opacity: ok ? 1 : 0.45 }}>
                <input type="checkbox" checked={on.has(k)} disabled={!ok} onChange={() => toggle(k)} />
                <span className="dot" style={{ background: LAYER_COLORS[k] }} />{t(`layer_${k}`)}
                {data[k] && on.has(k) && k !== "districts" && <span className="faint">({data[k]!.features.length})</span>}
              </label>;
            })}
            <span style={{ flex: 1 }} />
            <select value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: "auto" }} aria-label={t("period")}>
              {[7, 30, 90, 365].map((d) => <option key={d} value={d}>{d} {t("days")}</option>)}
            </select>
            <select value={district} onChange={(e) => setDistrict(e.target.value)} style={{ width: "auto" }} aria-label={t("district")}>
              <option value="">{t("district")}: {t("all")}</option>
              {districts.data?.map((d) => <option key={d.id} value={d.id}>{name(d)}</option>)}
            </select>
          </div>
          <div className="map-wrap" style={{ cursor: picking ? "crosshair" : undefined }}>
            {picking && !picking.lat && <div className="notice" style={{ position: "absolute", zIndex: 1000, insetInlineStart: 50, top: 10 }}>{t("pick_on_map")}</div>}
            <MapView layers={layers} fitKey="init" focus={focus} picking={!!picking && !picking.lat} onMapClick={(lat, lon) => picking && setPicking({ lat, lon })} />
          </div>
        </div>
        <div className="stack">
          <Card title={t("incidents")} icon={<Siren size={17} />}>
            {incidents.data?.length ? <div className="list">{incidents.data.map((i) => (
              <button key={i.id} className="btn ghost" style={{ justifyContent: "space-between", width: "100%", textAlign: "start", whiteSpace: "normal" }}
                      onClick={() => api(`/api/ops/incidents/${i.id}`).then(setIncident)}>
                <span><span className={`sev-${i.severity}`}>●</span> {i.title}<div className="small faint">{i.ref} · {fmtDate(i.started_at)}</div></span>
                <StatusBadge status={i.status} />
              </button>))}</div> : <div className="empty">{t("empty")}</div>}
          </Card>
          <Card title={t("live_feed")} icon={<Activity size={17} />}>
            <div className="list" style={{ maxHeight: 420, overflowY: "auto" }}>
              {feed.slice(0, 40).map((e, i) => (
                <div key={i} className="small">
                  <div className="row spread"><Badge tone={e.kind === "complaint" ? "warn" : e.kind === "incident_update" ? "bad" : e.kind === "violation" ? "bad" : "info"}>{e.kind}</Badge>
                    <span className="faint">{new Date(e.at).toLocaleTimeString(locale === "ar" ? "ar-SA-u-nu-latn" : "en-GB", { hour: "2-digit", minute: "2-digit" })}</span></div>
                  <div>{locale === "ar" ? e.title_ar : e.title_en} <span className="faint">{e.ref}</span></div>
                  {e.note && <div className="muted">{e.note}</div>}
                </div>))}
              {!feed.length && <div className="empty">{t("empty")}</div>}
            </div>
          </Card>
        </div>
      </div>
      {picking?.lat && <NewIncident lat={picking.lat} lon={picking.lon!} units={units.filter((u) => !u.restricted)} onClose={() => setPicking(null)}
        onCreated={(i) => { setPicking(null); incidents.reload(); summary.reload(); setData((d) => ({ ...d, incidents: undefined })); setOn((s) => new Set([...s, "incidents"])); setIncident(i); }} />}
      {incident && <IncidentDetail incident={incident} onClose={() => setIncident(null)} onFocus={(c) => setFocus(c)}
        onChanged={(i) => { setIncident(i); incidents.reload(); summary.reload(); }} />}
    </>
  );
}

function NewIncident({ lat, lon, units, onClose, onCreated }: { lat: number; lon: number; units: any[]; onClose: () => void; onCreated: (i: any) => void }) {
  const { t, name } = useI18n();
  const a = useAction();
  const [f, setF] = useState({ title: "", category: "flood", severity: 2, lead_unit_id: "", description: "" });
  const save = () => a.run(async () => {
    const i = await api("/api/ops/incidents", { body: { ...f, lead_unit_id: f.lead_unit_id ? Number(f.lead_unit_id) : null, lat, lon } });
    onCreated(await api(`/api/ops/incidents/${i.id}`));
  });
  return (
    <Modal title={t("new_incident")} onClose={onClose} footer={<><button className="btn" onClick={onClose}>{t("cancel")}</button><button className="btn primary" disabled={a.busy || f.title.length < 3} onClick={save}>{t("create")}</button></>}>
      <div className="small faint num">{lat.toFixed(5)}, {lon.toFixed(5)}</div>
      <Field label={t("title")}><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
      <div className="grid g3">
        <Field label={t("category")}><select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
          {["flood", "fire", "outage", "infrastructure", "public_health", "weather", "traffic", "other"].map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label={t("severity")}><select value={f.severity} onChange={(e) => setF({ ...f, severity: Number(e.target.value) })}>{[1, 2, 3, 4].map((s) => <option key={s}>{s}</option>)}</select></Field>
        <Field label={t("unit")}><select value={f.lead_unit_id} onChange={(e) => setF({ ...f, lead_unit_id: e.target.value })}>
          <option value="">–</option>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
      </div>
      <Field label={t("details")}><textarea value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
      <ErrorNote error={a.error} />
    </Modal>
  );
}

function IncidentDetail({ incident, onClose, onChanged, onFocus }: { incident: any; onClose: () => void; onChanged: (i: any) => void; onFocus: (c: [number, number]) => void }) {
  const { t, fmtDate, name } = useI18n();
  const { can } = useAuth();
  const a = useAction();
  const [note, setNote] = useState("");
  const near = useApi<any>(`/api/ops/incidents/${incident.id}/nearby`, { radius_m: 1500 });
  const post = (status?: string) => a.run(async () => {
    onChanged(await api(`/api/ops/incidents/${incident.id}/updates`, { body: { note: note || (status === "resolved" ? "Resolved" : "Update"), status } }));
    setNote("");
  });
  return (
    <Modal title={<><Siren size={16} className={`sev-${incident.severity}`} /> {incident.title}</>} onClose={onClose}>
      <div className="row"><StatusBadge status={incident.status} /><Badge>{incident.category}</Badge><Badge tone={incident.severity >= 3 ? "bad" : "warn"}>{t("severity")} {incident.severity}</Badge>
        <span className="small faint">{incident.ref} · {fmtDate(incident.started_at)}</span></div>
      {incident.description && <p className="muted" style={{ margin: 0 }}>{incident.description}</p>}
      <div className="list">{incident.updates.map((u: any, i: number) => (
        <div key={i} className="small"><span className="faint">{new Date(u.at).toLocaleString()}</span> — {u.note} {u.status && <StatusBadge status={u.status} />}</div>))}</div>
      {near.data && <div className="small"><strong>{t("nearby")} (1.5 km):</strong> {near.data.facilities.slice(0, 6).map((f: any) => `${name(f)} (${f.distance_m} m)`).join(" · ") || "–"}
        {near.data.requests.length > 0 && <div className="muted">{near.data.requests.length} {t("kpi_open_requests")}</div>}</div>}
      {can("ops.incident.manage") && incident.status !== "resolved" && (
        <div className="row"><input placeholder={t("note")} value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1 }} />
          <button className="btn" disabled={a.busy || note.length < 2} onClick={() => post()}>{t("add_update")}</button>
          <button className="btn" disabled={a.busy} onClick={() => post("monitoring")}>monitoring</button>
          <button className="btn primary" disabled={a.busy} onClick={() => post("resolved")}>{t("resolve")}</button></div>
      )}
      <ErrorNote error={a.error} />
      <button className="btn sm" onClick={() => { const g = (incident as any); api(`/api/ops/layers/incidents`, { params: { status: g.status } }).then((fc: any) => {
        const f = fc.features.find((x: any) => x.properties.id === g.id); if (f) { onFocus([f.geometry.coordinates[1], f.geometry.coordinates[0]]); onClose(); } }); }}>↗ map</button>
    </Modal>
  );
}
