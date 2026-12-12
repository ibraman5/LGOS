// Leaflet map with independent GeoJSON layers. Tiles come from server settings (an internal tile server
// is typical in government networks); polygons and points still render if tiles are unreachable.
import { useEffect, useRef } from "react";
import L from "leaflet";
import { useAuth } from "./auth";

export type LayerData = { key: string; data: GeoJSON.FeatureCollection; style: (f: GeoJSON.Feature) => L.PathOptions & { radius?: number }; popup: (f: GeoJSON.Feature) => string };

export const LAYER_COLORS: Record<string, string> = {
  districts: "#127783", requests: "#2a5ea8", complaints: "#a7782a", projects: "#1d7a4c", violations: "#b3261e",
  incidents: "#d1361f", facilities: "#6b7f99",
};

export function MapView({ layers, fitKey, onMapClick, focus, picking = false, tiles }: { layers: LayerData[]; fitKey?: string; onMapClick?: (lat: number, lon: number) => void; focus?: [number, number] | null; picking?: boolean; tiles?: { url: string; attribution: string } }) {
  const { me: staff } = useAuth();
  const me = staff ?? (tiles ? { settings: { map_tile_url: tiles.url, map_tile_attribution: tiles.attribution } } : null);
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const groups = useRef<Record<string, L.GeoJSON>>({});
  const fitted = useRef<string | null>(null);
  const clickRef = useRef(onMapClick);
  clickRef.current = onMapClick;

  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, preferCanvas: true }).setView([22.3, 47.1], 12);
    if (me?.settings.map_tile_url) {
      L.tileLayer(me.settings.map_tile_url, { attribution: me.settings.map_tile_attribution, maxZoom: 19 }).addTo(m);
    }
    m.on("click", (e: L.LeafletMouseEvent) => clickRef.current?.(e.latlng.lat, e.latlng.lng));
    map.current = m;
    return () => { m.remove(); map.current = null; groups.current = {}; };
  }, [me?.settings.map_tile_url, me?.settings.map_tile_attribution]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (picking) m.closePopup();
    const want = new Set(layers.map((l) => l.key));
    Object.entries(groups.current).forEach(([k, g]) => { if (!want.has(k)) { g.remove(); delete groups.current[k]; } });
    layers.forEach((l) => {
      groups.current[l.key]?.remove();
      // While picking a location, features are non-interactive so the click reaches the map.
      const g = L.geoJSON(l.data, {
        interactive: !picking,
        style: (f) => (f ? l.style(f) : {}),
        pointToLayer: (f, latlng) => L.circleMarker(latlng, { radius: 5, weight: 1, fillOpacity: 0.85, interactive: !picking, ...l.style(f) }),
        onEachFeature: (f, layer) => { if (!picking) layer.bindPopup(l.popup(f), { maxWidth: 320 }); },
      });
      g.addTo(m);
      if (l.key === "districts") g.bringToBack();
      groups.current[l.key] = g;
    });
    const base = groups.current["districts"];
    if (base && fitKey && fitted.current !== fitKey && base.getLayers().length) {
      m.fitBounds(base.getBounds(), { padding: [20, 20] });
      fitted.current = fitKey;
    }
  }, [layers, fitKey, picking]);

  useEffect(() => { if (focus && map.current) map.current.setView(focus, 15); }, [focus]);
  return <div ref={el} style={{ height: "100%", width: "100%" }} />;
}

export function esc(s: unknown): string {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c] as string));
}
