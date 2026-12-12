import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { api, describeError } from "./api";
import { useI18n } from "./i18n";
import { value as statusValue } from "./labels";

export function useApi<T = any>(path: string | null, params?: Record<string, unknown>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!path);
  const key = path ? path + JSON.stringify(params ?? {}) : null;
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    setError(null);
    try { setData(await api<T>(path, { params })); } catch (e) { setError(describeError(e)); } finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load, setData };
}

export function Loader({ state, children }: { state: { loading: boolean; error: string | null; reload: () => void }; children: ReactNode }) {
  const { t } = useI18n();
  if (state.error) return <div className="notice bad row spread"><span>{t("error")}: {state.error}</span><button className="btn sm" onClick={state.reload}>{t("retry")}</button></div>;
  if (state.loading) return <div className="empty">{t("loading")}</div>;
  return <>{children}</>;
}

export function Card({ title, icon, actions, children, className = "" }: { title?: ReactNode; icon?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && <div className="card-h"><h2>{icon}{title}</h2><div className="row">{actions}</div></div>}
      {children}
    </section>
  );
}

export function PageHeader({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) {
  return <div className="page-h"><div><h1>{title}</h1>{sub && <p>{sub}</p>}</div><div className="row">{actions}</div></div>;
}

export function Kpi({ label, value, sub, tone, href }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "ok" | "warn" | "bad"; href?: string }) {
  const color = tone === "bad" ? "var(--bad)" : tone === "warn" ? "var(--warn)" : tone === "ok" ? "var(--ok)" : undefined;
  const body = <div className="kpi"><span className="label">{label}</span><span className="value num" style={{ color }}>{value}</span>{sub && <span className="sub">{sub}</span>}</div>;
  return href ? <a className="card card-link" href={href}>{body}</a> : <div className="card">{body}</div>;
}

export function Badge({ tone, children }: { tone?: "ok" | "warn" | "bad" | "info" | "brand"; children: ReactNode }) {
  return <span className={`badge ${tone ?? ""}`}>{children}</span>;
}

export function Progress({ value, marker, tone }: { value: number; marker?: number; tone?: string }) {
  return (
    <div className="bar" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: tone }} />
      {marker !== undefined && <i style={{ insetInlineStart: `${Math.max(0, Math.min(100, marker))}%` }} />}
    </div>
  );
}

export function Modal({ title, onClose, children, footer }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true">
        <div className="row spread"><h2>{title}</h2><button className="btn ghost sm" onClick={onClose} aria-label="close"><X size={16} /></button></div>
        {children}
        {footer && <div className="row" style={{ justifyContent: "flex-end" }}>{footer}</div>}
      </div>
    </div>
  );
}

export function Field({ label, children }: { label: ReactNode; children: ReactNode }) {
  return <label className="field">{label}{children}</label>;
}

export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: [T, ReactNode][] }) {
  return <div className="tabs" role="tablist">{items.map(([k, label]) => <button key={k} role="tab" aria-selected={value === k} className={value === k ? "on" : ""} onClick={() => onChange(k)}>{label}</button>)}</div>;
}

export type Col<R> = { key: string; label: ReactNode; render?: (r: R) => ReactNode; num?: boolean; sort?: (r: R) => number | string | null };

export function Table<R>({ rows, cols, onRow, empty }: { rows: R[]; cols: Col<R>[]; onRow?: (r: R) => void; empty?: string }) {
  const { t } = useI18n();
  const [sort, setSort] = useState<{ k: string; dir: 1 | -1 } | null>(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = cols.find((c) => c.key === sort.k);
    if (!col?.sort) return rows;
    return [...rows].sort((a, b) => {
      const x = col.sort!(a), y = col.sort!(b);
      if (x === y) return 0;
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x > y ? 1 : -1) * sort.dir;
    });
  }, [rows, cols, sort]);
  if (!rows.length) return <div className="empty">{empty ?? t("empty")}</div>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr>{cols.map((c) => (
          <th key={c.key} className={`${c.num ? "n" : ""} ${c.sort ? "sortable" : ""}`}
              onClick={() => c.sort && setSort((s) => ({ k: c.key, dir: s?.k === c.key && s.dir === -1 ? 1 : -1 }))}>
            {c.label}{sort?.k === c.key ? (sort.dir === -1 ? " ↓" : " ↑") : ""}
          </th>))}</tr></thead>
        <tbody>{sorted.map((r, i) => (
          <tr key={i} className={onRow ? "clickable" : ""} onClick={() => onRow?.(r)}>
            {cols.map((c) => <td key={c.key} className={c.num ? "n" : ""}>{c.render ? c.render(r) : String((r as any)[c.key] ?? "–")}</td>)}
          </tr>))}</tbody>
      </table>
    </div>
  );
}

export function ErrorNote({ error }: { error: string | null }) {
  return error ? <div className="notice bad">{error}</div> : null;
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try { return await fn(); } catch (e) { setError(describeError(e)); return undefined; } finally { setBusy(false); }
  };
  return { busy, error, run, setError };
}

export function StatusBadge({ status }: { status: string }) {
  const { t, locale } = useI18n();
  const tone: Record<string, "ok" | "warn" | "bad" | "info" | "brand"> = {
    executed: "ok", approved: "ok", done: "ok", achieved: "ok", resolved: "ok", active: "bad", submitted: "info",
    proposed: "info", in_progress: "info", monitoring: "warn", partial: "warn", open: "warn", rejected: "bad",
    failed: "bad", not_achieved: "bad", draft: "brand", superseded: "brand", returned: "warn", posted: "ok", awarded: "ok",
    enacted: "ok", judgment: "ok", pending: "warn", escalated: "bad", evaluation: "warn", completed: "ok",
  };
  const label = t(`plan_status_${status}`) !== `plan_status_${status}` ? t(`plan_status_${status}`) : statusValue(status, locale);
  return <Badge tone={tone[status]}>{label}</Badge>;
}
