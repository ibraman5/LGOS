import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { Bell, BookOpen, Bot, Briefcase, Building2, Coins, Factory, FileBarChart, FileStack, FlaskConical, Gavel, GitMerge, Globe, HardHat, Landmark, LayoutDashboard, LogOut, Map, Menu, Moon, ScrollText, Search, Shield, ShieldCheck, Siren, Sun, Users } from "lucide-react";
import { api } from "./api";
import { useAuth } from "./auth";
import { useI18n } from "./i18n";
import { Modal } from "./ui";

type Item = { to: string; key: string; icon: ReactNode; show: boolean };

export function Shell({ children }: { children: ReactNode }) {
  const { me, can, has, logout } = useAuth();
  const { t, tr, locale, setLocale, name, fmtDate } = useI18n();
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState<any[] | null>(null);
  const [theme, setTheme] = useState<string>(() => { try { return localStorage.getItem("lgos_theme") || "auto"; } catch { return "auto"; } });
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    try { localStorage.setItem("lgos_theme", theme); } catch { /* ignore */ }
  }, [theme]);
  if (!me) return null;
  const anyOf = (...p: string[]) => p.some(can);
  const groups: [string, Item[]][] = [
    ["nav_group_decide", [
      { to: "/", key: "nav_command", icon: <LayoutDashboard size={18} />, show: has("dashboard") },
      { to: "/simulator", key: "nav_simulator", icon: <FlaskConical size={18} />, show: has("simulator") && can("simulator.run") },
      { to: "/memory", key: "nav_memory", icon: <ScrollText size={18} />, show: has("memory") && anyOf("memory.read", "directive.update") },
      { to: "/advisor", key: "nav_advisor", icon: <Bot size={18} />, show: has("advisor") && can("advisor.use") },
    ]],
    ["nav_group_operate", [
      { to: "/ops", key: "nav_ops", icon: <Map size={18} />, show: has("ops") && can("ops.read") },
      { to: "/org", key: "nav_org", icon: <Building2 size={18} />, show: can("org.read") },
      { to: "/restructuring", key: "nav_restructuring", icon: <GitMerge size={18} />, show: has("restructuring") && anyOf("org.restructure.draft", "org.restructure.approve", "org.restructure.execute") },
      { to: "/projects", key: "nav_projects", icon: <HardHat size={18} />, show: has("projects") && can("projects.read") },
      { to: "/finance", key: "nav_finance", icon: <Coins size={18} />, show: has("finance") && can("finance.read") },
      { to: "/cases", key: "nav_cases", icon: <FileStack size={18} />, show: has("workflow") && can("workflow.read") },
      { to: "/workflows", key: "nav_workflows", icon: <GitMerge size={18} />, show: has("workflow") && can("workflow.design") && !can("workflow.read") },
      { to: "/procurement", key: "nav_procurement", icon: <Briefcase size={18} />, show: has("procurement") && anyOf("procurement.read", "assets.manage") },
      { to: "/hr", key: "nav_hr", icon: <Users size={18} />, show: has("hr") && anyOf("hr.read", "hr.manage", "hr.payroll.prepare", "hr.payroll.approve") },
      { to: "/companies", key: "nav_companies", icon: <Factory size={18} />, show: has("companies") && can("companies.read") },
      { to: "/safety", key: "nav_safety", icon: <Siren size={18} />, show: has("police") && can("police.read") },
    ]],
    ["nav_group_govern", [
      { to: "/oversight", key: "nav_oversight", icon: <ShieldCheck size={18} />, show: has("oversight") && anyOf("oversight.read", "oversight.manage", "oversight.respond", "integrity.declare") },
      { to: "/judiciary", key: "nav_judiciary", icon: <Gavel size={18} />, show: has("judiciary") && anyOf("judiciary.stats", "judiciary.read") },
      { to: "/legislation", key: "nav_legislation", icon: <BookOpen size={18} />, show: has("judiciary") && anyOf("legislation.draft", "legislation.enact", "judiciary.read", "judiciary.stats") },
      { to: "/reports", key: "nav_reports", icon: <FileBarChart size={18} />, show: has("reports") && can("reports.use") },
    ]],
    ["nav_group_system", [
      { to: "/admin", key: "nav_admin", icon: <Shield size={18} />, show: anyOf("admin.users", "admin.roles", "admin.modules", "admin.settings", "audit.read", "admin.delegate") },
    ]],
  ];
  const cycleTheme = () => setTheme(theme === "auto" ? "dark" : theme === "dark" ? "light" : "auto");
  const loadNotes = async () => {
    setNotes(await api("/api/notifications"));
    await api("/api/notifications/read", { method: "POST" });
  };
  return (
    <div className="shell">
      <aside className={`side ${open ? "open" : ""}`} aria-label="navigation">
        <div className="brand">
          <div className="brand-mark"><Landmark size={19} /></div>
          <div className="brand-name">{name(me.government) || t("app_name")}<div className="faint small">LGOS</div></div>
        </div>
        <nav className="nav">
          {groups.map(([g, items]) => items.some((i) => i.show) && (
            <div key={g}>
              <div className="nav-group">{t(g)}</div>
              {items.filter((i) => i.show).map((i) => (
                <NavLink key={i.to} to={i.to} end={i.to === "/"}>{i.icon}{t(i.key)}</NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div style={{ marginTop: "auto", padding: 10 }} className="small muted">
          <div style={{ fontWeight: 600, color: "var(--text)" }}>{me.user.full_name}</div>
          <div>{me.grants.map((g) => g.role).join(" · ")}</div>
        </div>
      </aside>
      <div className="main">
        {me.government?.is_demo && <div className="demo-banner">⚑ {t("demo_banner")}</div>}
        <header className="topbar">
          <div className="row">
            <button className="btn ghost sm menu-btn" onClick={() => setOpen(!open)} aria-label="menu"><Menu size={18} /></button>
            {me.mfa_needed_for_roles.length > 0 && <span className="badge warn">MFA: {me.mfa_needed_for_roles.join(", ")}</span>}
          </div>
          <GlobalSearch />
          <div className="row">
            <button className="btn ghost sm" onClick={loadNotes} aria-label="notifications">
              <Bell size={17} />{me.unread_notifications > 0 && <span className="badge bad">{me.unread_notifications}</span>}
            </button>
            <button className="btn ghost sm" onClick={cycleTheme} title={t("theme")}>{theme === "dark" ? <Moon size={17} /> : <Sun size={17} />}<span className="small">{theme}</span></button>
            {has("portal") && <a className="btn ghost sm" href="/portal" title={tr("بوابة المواطنين", "Citizen portal")}><Globe size={17} /></a>}
            <button className="btn sm" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>{t("language")}</button>
            <button className="btn ghost sm" onClick={logout} title={t("sign_out")}><LogOut size={17} /></button>
          </div>
        </header>
        {open && <div className="overlay" style={{ background: "rgba(0,0,0,.25)", zIndex: 900 }} onClick={() => setOpen(false)} />}
        <main className="content">{children}</main>
      </div>
      {notes && (
        <Modal title={<><Bell size={16} /> </>} onClose={() => setNotes(null)}>
          {notes.length ? <div className="list">{notes.map((n) => (
            <div key={n.id}><div style={{ fontWeight: 500 }}>{n.link ? <a href={n.link}>{n.title}</a> : n.title}</div>
              {n.body && <div className="small muted">{n.body}</div>}<div className="small faint">{fmtDate(n.created_at)}</div></div>
          ))}</div> : <div className="empty">{t("empty")}</div>}
        </Modal>
      )}
    </div>
  );
}

const GROUP_LABEL: Record<string, [string, string]> = {
  units: ["الجهات", "Units"], projects: ["المشاريع", "Projects"], memory: ["الذاكرة المؤسسية", "Memory"], cases: ["المعاملات", "Cases"],
  contracts: ["العقود", "Contracts"], vendors: ["الموردون", "Vendors"], employees: ["الموظفون", "Employees"], companies: ["الشركات", "Companies"],
  regulations: ["اللوائح", "Regulations"],
};

function GlobalSearch() {
  const { tr } = useI18n();
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any>(null);
  const loc = useLocation();
  useEffect(() => { setRes(null); setQ(""); }, [loc.pathname]);
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return; }
    const h = setTimeout(() => { api("/api/search", { params: { q } }).then(setRes).catch(() => setRes(null)); }, 280);
    return () => clearTimeout(h);
  }, [q]);
  const KIND: Record<string, string> = { decision: "/memory?decision=", lesson: "/memory?tab=lessons&id=", directive: "/memory?tab=directives&id=", project: "/projects/", regulation: "/legislation?id=" };
  return (
    <div className="search-box">
      <div className="row" style={{ flexWrap: "nowrap" }}><Search size={16} className="faint" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr("بحث في كل شيء: جهة، مشروع، قرار، معاملة، عقد…", "Search everything: unit, project, decision, case, contract…")} onKeyDown={(e) => e.key === "Escape" && setQ("")} /></div>
      {res && <div className="search-pop">
        {res.groups.length === 0 && !res.related?.results?.length && <div className="empty small">{tr("لا نتائج", "No results")}</div>}
        {res.groups.map((g: any) => <div key={g.kind}><div className="grp">{tr(...(GROUP_LABEL[g.kind] ?? [g.kind, g.kind]))}</div>
          {g.items.map((i: any) => <a key={g.kind + i.id} href={i.link}>{i.title} <span className="small faint">{i.sub}</span></a>)}</div>)}
        {res.related?.results?.length > 0 && <div><div className="grp">{tr("ذو صلة", "Related")} ({res.related.mode === "lexical" ? tr("مطابقة لفظية", "word match") : tr("دلالي", "semantic")})</div>
          {res.related.results.map((r: any) => <a key={r.entity_type + r.entity_id} href={(KIND[r.entity_type] ?? "/") + r.entity_id}>{r.title} <span className="small faint">{r.entity_type} · {Math.round(r.score * 100)}%</span></a>)}</div>}
      </div>}
    </div>
  );
}
