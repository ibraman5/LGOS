import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle2, Plus, ShieldCheck, XCircle } from "lucide-react";
import { api } from "../api";
import { useAuth } from "../auth";
import { useI18n } from "../i18n";
import { Badge, Card, ErrorNote, Field, Loader, Modal, PageHeader, Table, Tabs, useAction, useApi } from "../ui";
import { useUnits } from "../units";

type Tab = "modules" | "roles" | "users" | "delegation" | "audit" | "settings" | "security";

export default function Admin() {
  const { t } = useI18n();
  const { can } = useAuth();
  const [sp, setSp] = useSearchParams();
  const items = ([
    ["modules", t("modules"), true], ["roles", t("roles"), can("admin.roles")], ["users", t("users"), can("admin.users") || can("admin.roles")],
    ["delegation", t("delegation"), can("admin.delegate")], ["audit", t("audit"), can("audit.read")], ["settings", t("settings"), can("admin.settings")],
    ["security", t("enable_mfa"), true],
  ] as [Tab, string, boolean][]).filter((x) => x[2]).map(([k, l]) => [k, l] as [Tab, string]);
  const tab = (sp.get("tab") as Tab) || items[0][0];
  return (
    <>
      <PageHeader title={t("adm_title")} />
      <Tabs value={tab} onChange={(v) => setSp({ tab: v })} items={items} />
      {tab === "modules" && <Modules />}
      {tab === "roles" && <Roles />}
      {tab === "users" && <Users />}
      {tab === "delegation" && <Delegation />}
      {tab === "audit" && <Audit />}
      {tab === "settings" && <Settings />}
      {tab === "security" && <Mfa />}
    </>
  );
}

function Modules() {
  const { t, name } = useI18n();
  const { can, refresh } = useAuth();
  const list = useApi<any[]>("/api/admin/modules");
  const a = useAction();
  const toggle = (m: any) => a.run(async () => { await api(`/api/admin/modules/${m.key}`, { method: "PUT", body: { enabled: !m.enabled } }); list.reload(); refresh(); });
  return <Card><ErrorNote error={a.error} /><Loader state={list}><Table rows={list.data ?? []} cols={[
    { key: "n", label: t("modules"), render: (m: any) => <span style={{ fontWeight: 500 }}>{name(m)}</span> },
    { key: "key", label: "key", render: (m: any) => <code className="small">{m.key}</code> },
    { key: "deps", label: t("depends_on"), render: (m: any) => <span className="small">{m.depends_on.join(", ") || "–"}</span> },
    { key: "st", label: t("status"), render: (m: any) => m.core ? <Badge tone="brand">core</Badge> : !m.installed ? <Badge>{t("planned_phase")} {m.note}</Badge>
      : <Badge tone={m.enabled ? "ok" : undefined}>{m.enabled ? t("enabled") : "off"}</Badge> },
    { key: "act", label: "", render: (m: any) => can("admin.modules") && !m.core && m.installed && <button className="btn sm" disabled={a.busy} onClick={() => toggle(m)}>{m.enabled ? "disable" : "enable"}</button> }]} /></Loader></Card>;
}

function Roles() {
  const { t, name, locale } = useI18n();
  const roles = useApi<any[]>("/api/admin/roles");
  const perms = useApi<any[]>("/api/admin/permissions");
  const [edit, setEdit] = useState<any | null>(null);
  const a = useAction();
  const save = () => a.run(async () => {
    if (edit.id) await api(`/api/admin/roles/${edit.id}`, { method: "PATCH", body: { name_ar: edit.name_ar, name_en: edit.name_en, permissions: edit.permissions, require_mfa: edit.require_mfa } });
    else await api("/api/admin/roles", { body: edit });
    setEdit(null); roles.reload();
  });
  const byModule = (perms.data ?? []).reduce((m: Record<string, any[]>, p) => ({ ...m, [p.module]: [...(m[p.module] ?? []), p] }), {});
  return (
    <Card actions={<button className="btn primary" onClick={() => setEdit({ key: "", name_ar: "", name_en: "", permissions: [], require_mfa: false, domain: "executive" })}><Plus size={15} />{t("new_role")}</button>}>
      <Loader state={roles}><Table rows={roles.data ?? []} onRow={(r: any) => setEdit({ ...r })} cols={[
        { key: "n", label: t("roles"), render: (r: any) => <span style={{ fontWeight: 500 }}>{name(r)}</span> }, { key: "key", label: "key" },
        { key: "domain", label: "domain", render: (r: any) => <Badge tone={r.domain !== "executive" ? "brand" : undefined}>{r.domain}</Badge> },
        { key: "mfa", label: "MFA", render: (r: any) => r.require_mfa ? <ShieldCheck size={15} /> : "" },
        { key: "p", label: t("permissions"), num: true, render: (r: any) => r.permissions.length }]} /></Loader>
      {edit && <Modal title={edit.id ? name(edit) : t("new_role")} onClose={() => setEdit(null)} footer={<button className="btn primary" disabled={a.busy} onClick={save}>{t("save")}</button>}>
        <div className="grid g3">{!edit.id && <Field label="key"><input value={edit.key} onChange={(e) => setEdit({ ...edit, key: e.target.value })} /></Field>}
          <Field label="name_ar"><input value={edit.name_ar} onChange={(e) => setEdit({ ...edit, name_ar: e.target.value })} /></Field>
          <Field label="name_en"><input value={edit.name_en} onChange={(e) => setEdit({ ...edit, name_en: e.target.value })} /></Field>
          {!edit.id && <Field label="domain"><select value={edit.domain} onChange={(e) => setEdit({ ...edit, domain: e.target.value })}><option>executive</option><option>oversight</option><option>judicial</option></select></Field>}
        </div>
        <label className="check"><input type="checkbox" checked={edit.require_mfa} onChange={(e) => setEdit({ ...edit, require_mfa: e.target.checked })} />MFA</label>
        <div className="stack" style={{ maxHeight: 360, overflowY: "auto" }}>{Object.entries(byModule).map(([mod, ps]) => (
          <div key={mod}><div className="small muted" style={{ fontWeight: 600 }}>{mod}</div><div className="grid g2" style={{ gap: 4 }}>{(ps as any[]).map((p) => (
            <label key={p.key} className="check small"><input type="checkbox" checked={edit.permissions.includes(p.key)}
              onChange={(e) => setEdit({ ...edit, permissions: e.target.checked ? [...edit.permissions, p.key] : edit.permissions.filter((x: string) => x !== p.key) })} />
              {locale === "ar" ? p.ar : p.en} {p.sensitive && <Badge tone="warn">!</Badge>}</label>))}</div></div>))}</div>
        <ErrorNote error={a.error} /></Modal>}
    </Card>
  );
}

function Users() {
  const { t, name, fmtDate } = useI18n();
  const { can } = useAuth();
  const { units, byId } = useUnits();
  const users = useApi<any[]>("/api/admin/users");
  const roles = useApi<any[]>("/api/admin/roles");
  const assigns = useApi<any[]>("/api/admin/assignments");
  const [nu, setNu] = useState<any | null>(null);
  const [as, setAs] = useState<any | null>(null);
  const a = useAction();
  return (
    <div className="stack">
      <Card title={t("users")} actions={can("admin.users") && <button className="btn primary" onClick={() => setNu({ username: "", full_name: "", password: "" })}><Plus size={15} />{t("new_user")}</button>}>
        <Loader state={users}><Table rows={users.data ?? []} cols={[{ key: "full_name", label: t("full_name") }, { key: "username", label: t("username") },
          { key: "mfa", label: "MFA", render: (u: any) => u.mfa_enabled ? <CheckCircle2 size={15} color="var(--ok)" /> : "" },
          { key: "act", label: t("status"), render: (u: any) => u.locked ? <Badge tone="bad">locked</Badge> : u.is_active ? <Badge tone="ok">active</Badge> : <Badge>off</Badge> },
          { key: "last", label: "last login", render: (u: any) => fmtDate(u.last_login_at) },
          { key: "x", label: "", render: (u: any) => can("admin.roles") && <button className="btn sm" onClick={() => setAs({ user_id: u.id, role_id: "", scope_unit_id: "", is_unit_head: false, valid_until: "", reason: "" })}>{t("assign_role")}</button> }]} /></Loader>
      </Card>
      <Card title={t("permissions")}>
        <Loader state={assigns}><Table rows={assigns.data ?? []} cols={[{ key: "user_name", label: t("users") },
          { key: "role", label: t("roles"), render: (r: any) => name({ name_ar: r.role_name_ar, name_en: r.role_name_en }) },
          { key: "scope", label: t("scope"), render: (r: any) => r.scope_unit_id ? name(byId.get(r.scope_unit_id)) || `#${r.scope_unit_id}` : t("whole_government") },
          { key: "head", label: "", render: (r: any) => <>{r.is_unit_head && <Badge tone="brand">{t("unit_head")}</Badge>}{r.delegated_from_id && <Badge tone="info">{t("delegation")}</Badge>}</> },
          { key: "until", label: t("valid_until"), render: (r: any) => fmtDate(r.valid_until) },
          { key: "x", label: "", render: (r: any) => can("admin.roles") && <button className="btn sm danger" onClick={() => { const reason = prompt(t("justification")); if (reason && reason.length >= 3) a.run(async () => { await api(`/api/admin/assignments/${r.id}/revoke`, { method: "POST", params: { reason } }); assigns.reload(); }); }}>{t("revoke")}</button> }]} /></Loader>
        <ErrorNote error={a.error} />
      </Card>
      {nu && <Modal title={t("new_user")} onClose={() => setNu(null)} footer={<button className="btn primary" disabled={a.busy} onClick={() => a.run(async () => { await api("/api/admin/users", { body: nu }); setNu(null); users.reload(); })}>{t("save")}</button>}>
        <Field label={t("full_name")}><input value={nu.full_name} onChange={(e) => setNu({ ...nu, full_name: e.target.value })} /></Field>
        <Field label={t("username")}><input value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} /></Field>
        <Field label={t("password")}><input type="password" autoComplete="new-password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} /></Field>
        <ErrorNote error={a.error} /></Modal>}
      {as && <Modal title={t("assign_role")} onClose={() => setAs(null)} footer={<button className="btn primary" disabled={a.busy || !as.role_id} onClick={() => a.run(async () => {
          const r = await api("/api/admin/assignments", { body: { ...as, role_id: Number(as.role_id), scope_unit_id: as.scope_unit_id ? Number(as.scope_unit_id) : null, valid_until: as.valid_until || null } });
          setAs(null); assigns.reload(); if (r.handover_brief_id) location.href = `/memory?tab=handovers&brief=${r.handover_brief_id}`; })}>{t("save")}</button>}>
        <Field label={t("roles")}><select value={as.role_id} onChange={(e) => setAs({ ...as, role_id: e.target.value })}><option value="">—</option>{roles.data?.map((r) => <option key={r.id} value={r.id}>{name(r)}</option>)}</select></Field>
        <Field label={t("scope")}><select value={as.scope_unit_id} onChange={(e) => setAs({ ...as, scope_unit_id: e.target.value })}><option value="">{t("whole_government")}</option>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
        <label className="check"><input type="checkbox" checked={as.is_unit_head} onChange={(e) => setAs({ ...as, is_unit_head: e.target.checked })} />{t("unit_head")}</label>
        <Field label={t("valid_until")}><input type="datetime-local" value={as.valid_until} onChange={(e) => setAs({ ...as, valid_until: e.target.value })} /></Field>
        <Field label={t("justification")}><input value={as.reason} onChange={(e) => setAs({ ...as, reason: e.target.value })} /></Field>
        <ErrorNote error={a.error} /></Modal>}
    </div>
  );
}

function Delegation() {
  const { t, name } = useI18n();
  const { me, refresh } = useAuth();
  const { byId, units } = useUnits();
  const users = useApi<any[]>("/api/admin/users");
  const mine = useApi<any[]>("/api/admin/assignments", { user_id: me?.user.id });
  const granted = useApi<any[]>("/api/admin/assignments");
  const [f, setF] = useState<any>({ from_assignment_id: "", to_user_id: "", valid_until: "", scope_unit_id: "", reason: "" });
  const a = useAction();
  return (
    <div className="grid g2">
      <Card title={t("delegate")}>
        <div className="stack">
          <Field label={t("my_assignments")}><select value={f.from_assignment_id} onChange={(e) => setF({ ...f, from_assignment_id: e.target.value })}><option value="">—</option>
            {mine.data?.filter((x) => !x.delegated_from_id).map((x) => <option key={x.id} value={x.id}>{name({ name_ar: x.role_name_ar, name_en: x.role_name_en })} – {x.scope_unit_id ? name(byId.get(x.scope_unit_id)) : t("whole_government")}</option>)}</select></Field>
          <Field label={t("users")}><select value={f.to_user_id} onChange={(e) => setF({ ...f, to_user_id: e.target.value })}><option value="">—</option>{users.data?.filter((u) => u.id !== me?.user.id).map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}</select></Field>
          <Field label={t("scope")}><select value={f.scope_unit_id} onChange={(e) => setF({ ...f, scope_unit_id: e.target.value })}><option value="">({t("all")})</option>{units.map((u) => <option key={u.id} value={u.id}>{name(u)}</option>)}</select></Field>
          <Field label={t("valid_until")}><input type="datetime-local" value={f.valid_until} onChange={(e) => setF({ ...f, valid_until: e.target.value })} /></Field>
          <Field label={t("justification")}><input value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} /></Field>
          <ErrorNote error={a.error} />
          <button className="btn primary" disabled={a.busy || !f.from_assignment_id || !f.to_user_id || !f.valid_until} onClick={() => a.run(async () => {
            await api("/api/delegations", { body: { ...f, from_assignment_id: Number(f.from_assignment_id), to_user_id: Number(f.to_user_id), scope_unit_id: f.scope_unit_id ? Number(f.scope_unit_id) : null, valid_until: new Date(f.valid_until).toISOString() } });
            granted.reload(); refresh(); })}>{t("delegate")}</button>
        </div>
      </Card>
      <Card title={t("delegation")}>
        <Table rows={(granted.data ?? []).filter((x) => x.delegated_from_id)} cols={[{ key: "user_name", label: t("users") },
          { key: "r", label: t("roles"), render: (r: any) => name({ name_ar: r.role_name_ar, name_en: r.role_name_en }) },
          { key: "valid_until", label: t("valid_until"), render: (r: any) => new Date(r.valid_until).toLocaleString() },
          { key: "x", label: "", render: (r: any) => <button className="btn sm danger" onClick={() => a.run(async () => { await api(`/api/admin/assignments/${r.id}/revoke`, { method: "POST", params: { reason: "ended by delegator" } }); granted.reload(); })}>{t("revoke")}</button> }]} />
      </Card>
    </div>
  );
}

function Audit() {
  const { t } = useI18n();
  const [action, setAction] = useState("");
  const list = useApi<any[]>("/api/audit", { action: action || undefined, limit: 200 });
  const [verify, setVerify] = useState<any>(null);
  const a = useAction();
  return (
    <Card actions={<><input placeholder="action prefix, e.g. restructuring" value={action} onChange={(e) => setAction(e.target.value)} style={{ width: 260 }} />
      <button className="btn" disabled={a.busy} onClick={() => a.run(async () => setVerify(await api("/api/audit/verify")))}>{t("verify_chain")}</button></>}>
      {verify && <div className={`notice ${verify.valid ? "ok" : "bad"}`} style={{ marginBottom: 10 }}>{verify.valid ? <><CheckCircle2 size={15} /> {verify.checked} events · {verify.head?.slice(0, 16)}…</>
        : <><XCircle size={15} /> broken at #{verify.broken_at_id}: {verify.reason}</>}</div>}
      <ErrorNote error={a.error} />
      <Loader state={list}><Table rows={list.data ?? []} cols={[{ key: "id", label: "#", num: true }, { key: "at", label: t("date"), render: (e: any) => new Date(e.at).toLocaleString() },
        { key: "actor_name", label: t("users"), render: (e: any) => e.actor_name ?? "system" }, { key: "action", label: "action", render: (e: any) => <code className="small">{e.action}</code> },
        { key: "summary", label: t("details"), render: (e: any) => <div><div>{e.summary}</div>{e.justification && <div className="small muted">{t("justification")}: {e.justification}</div>}</div> },
        { key: "s", label: "", render: (e: any) => e.sensitivity === "sensitive" ? <Badge tone="warn">sensitive</Badge> : "" }]} /></Loader>
    </Card>
  );
}

function Settings() {
  const { t } = useI18n();
  const p = useApi<any>("/api/settings/profile");
  const types = useApi<any[]>("/api/settings/unit-types");
  const [f, setF] = useState<any>(null);
  const a = useAction();
  const v = f ?? p.data;
  return (
    <div className="grid g2">
      <Card title={t("settings")}><Loader state={p}>{v && <div className="stack">
        {(["name_ar", "name_en", "gov_type", "level", "selection_model", "currency"] as const).map((k) => <Field key={k} label={k}><input value={v[k] ?? ""} onChange={(e) => setF({ ...v, [k]: e.target.value })} /></Field>)}
        <Field label="jurisdictions"><input value={(v.jurisdictions ?? []).join(", ")} onChange={(e) => setF({ ...v, jurisdictions: e.target.value.split(",").map((s: string) => s.trim()).filter(Boolean) })} /></Field>
        <ErrorNote error={a.error} />
        <button className="btn primary" disabled={a.busy || !f} onClick={() => a.run(async () => { await api("/api/settings/profile", { method: "PUT", body: { ...f, default_locale: f.default_locale ?? "ar", fiscal_year_start_month: f.fiscal_year_start_month ?? 1 } }); setF(null); p.reload(); })}>{t("save")}</button>
      </div>}</Loader></Card>
      <Card title="unit types"><Loader state={types}><Table rows={types.data ?? []} cols={[{ key: "key", label: "key" }, { key: "name_ar", label: "name_ar" }, { key: "name_en", label: "name_en" }, { key: "kind", label: "kind" }, { key: "rank", label: "rank", num: true }]} /></Loader></Card>
    </div>
  );
}

function Mfa() {
  const { t } = useI18n();
  const { me, refresh } = useAuth();
  const [setup, setSetup] = useState<any>(null);
  const [code, setCode] = useState("");
  const a = useAction();
  if (me?.user.mfa_enabled) return <Card><div className="notice ok"><CheckCircle2 size={15} /> MFA</div></Card>;
  return (
    <Card title={t("enable_mfa")}>
      {!setup ? <button className="btn primary" disabled={a.busy} onClick={() => a.run(async () => setSetup(await api("/api/auth/mfa/setup", { method: "POST" })))}>{t("enable_mfa")}</button> : (
        <div className="stack">
          <div className="small">Authenticator secret / مفتاح التطبيق: <code style={{ direction: "ltr" }}>{setup.secret}</code></div>
          <div className="small faint" style={{ wordBreak: "break-all", direction: "ltr" }}>{setup.otpauth_uri}</div>
          <Field label={t("mfa_code")}><input inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></Field>
          <button className="btn primary" disabled={a.busy || code.length < 6} onClick={() => a.run(async () => { await api("/api/auth/mfa/enable", { body: { code } }); refresh(); })}>{t("verify")}</button>
        </div>)}
      <ErrorNote error={a.error} />
    </Card>
  );
}
