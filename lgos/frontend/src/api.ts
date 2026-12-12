// API client: same-origin, cookie session, CSRF double-submit header on every state-changing request.

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : (detail as { message?: string })?.message || `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

function csrf(path = ""): string {
  const name = path.startsWith("/api/portal/") ? "lgos_ccsrf" : "lgos_csrf";
  const m = document.cookie.match(new RegExp(`(?:^|;\\s*)${name}=([^;]+)`));
  return m ? decodeURIComponent(m[1]) : "";
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; params?: Record<string, unknown> } = {}): Promise<T> {
  const method = opts.method || (opts.body !== undefined ? "POST" : "GET");
  let url = path;
  if (opts.params) {
    const q = new URLSearchParams();
    Object.entries(opts.params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
    });
    const s = q.toString();
    if (s) url += (url.includes("?") ? "&" : "?") + s;
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrf(path);
  const res = await fetch(url, { method, headers, credentials: "same-origin", body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined });
  if (res.status === 401 && !path.startsWith("/api/auth/") && !path.startsWith("/api/portal/")) onUnauthorized?.();
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? data);
  return data as T;
}

export function describeError(e: unknown): string {
  if (e instanceof ApiError) {
    const d = e.detail as any;
    if (typeof d === "string") return d;
    if (Array.isArray(d) && typeof d[0] === "string") return d.join(" • ");
    if (Array.isArray(d)) return d.map((x) => `${(x.loc || []).slice(-1)[0] ?? ""}: ${x.msg}`).join("; ");
    if (d?.problems) return `${d.message ?? ""} ${d.problems.join(" • ")}`;
    if (d?.blockers) return `${d.message} ${d.blockers.map((b: any) => (b.modules ? b.modules.join(", ") : b.items.join(", "))).join(" • ")}`;
    if (d?.message) return d.message;
    if (d?.password) return d.password.join("; ");
    return `HTTP ${e.status}`;
  }
  return String((e as Error)?.message ?? e);
}

/** multipart upload (attachments, photos) with the CSRF header */
export async function upload<T = any>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  const fd = new FormData();
  Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
  fd.append("file", file);
  const res = await fetch(path, { method: "POST", body: fd, credentials: "same-origin", headers: { "X-CSRF-Token": csrf(path), Accept: "application/json" } });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, data?.detail ?? data);
  return data as T;
}
