import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler } from "./api";

export type Me = {
  user: { id: number; username: string; full_name: string; locale: string; mfa_enabled: boolean; home_unit_id: number | null };
  permissions: string[];
  grants: { assignment_id: number; role: string; scope_unit_id: number | null; scope_district_id: number | null; valid_until: string | null; delegated: boolean }[];
  mfa_needed_for_roles: string[];
  modules: string[];
  government: { name_ar: string; name_en: string; gov_type: string; level: string; currency: string; is_demo: boolean } | null;
  settings: { map_tile_url: string; map_tile_attribution: string; llm_provider: string; env: string };
  unread_notifications: number;
};

type Ctx = { me: Me | null; loading: boolean; refresh: () => Promise<void>; logout: () => Promise<void>;
  can: (perm: string) => boolean; has: (module: string) => boolean };

const AuthCtx = createContext<Ctx>(null as unknown as Ctx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    try { setMe(await api<Me>("/api/auth/me")); } catch { setMe(null); } finally { setLoading(false); }
  }, []);
  useEffect(() => { setUnauthorizedHandler(() => setMe(null)); refresh(); }, [refresh]);
  const logout = async () => { try { await api("/api/auth/logout", { method: "POST" }); } finally { setMe(null); } };
  const can = (perm: string) => !!me?.permissions.includes(perm);
  const has = (m: string) => !!me?.modules.includes(m);
  return <AuthCtx.Provider value={{ me, loading, refresh, logout, can, has }}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);
