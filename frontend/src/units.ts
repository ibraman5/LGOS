import { useEffect, useState } from "react";
import { api } from "./api";

export type Unit = {
  id: number; code: string; name_ar: string; name_en: string; type_key: string; type_kind: string | null;
  type_name_ar: string | null; type_name_en: string | null; admin_parent_id: number | null; financial_parent_id: number | null;
  oversight_parent_id: number | null; independence: string; status: string; mandate: string | null; restricted?: boolean;
  employees?: number; budget?: string; open_requests?: number; projects?: number;
};

let cache: Promise<Unit[]> | null = null;

export function invalidateUnits() { cache = null; }

/** Units the user can see, shared across pages (refreshed after restructuring). */
export function useUnits(includeArchived = false) {
  const [units, setUnits] = useState<Unit[]>([]);
  useEffect(() => {
    const p = includeArchived ? api<Unit[]>("/api/org/units", { params: { include_archived: true } })
      : (cache ??= api<Unit[]>("/api/org/units").catch(() => { cache = null; return []; }));
    p.then(setUnits);
  }, [includeArchived]);
  const byId = new Map(units.map((u) => [u.id, u]));
  return { units, byId };
}
