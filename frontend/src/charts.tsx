// Small, dependency-free SVG charts that follow the theme tokens and work in RTL.
import { useState } from "react";
import { useI18n } from "./i18n";

type Pt = { label: string; value: number | null };

export function LineChart({ series, height = 180, format = (v: number) => String(v), yMin, yMax }: {
  series: { name: string; color: string; points: Pt[] }[]; height?: number; format?: (v: number) => string; yMin?: number; yMax?: number;
}) {
  const { dir } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  const W = 560, H = height, P = { l: 44, r: 12, t: 12, b: 26 };
  const all = series.flatMap((s) => s.points.map((p) => p.value)).filter((v): v is number => v !== null);
  if (!all.length) return <div className="empty">–</div>;
  const lo = yMin ?? Math.min(...all), hi = yMax ?? Math.max(...all);
  const span = hi - lo || 1;
  const n = series[0].points.length;
  const x = (i: number) => {
    const fx = P.l + (n === 1 ? 0.5 : i / (n - 1)) * (W - P.l - P.r);
    return dir === "rtl" ? W - fx : fx;
  };
  const y = (v: number) => P.t + (1 - (v - lo) / span) * (H - P.t - P.b);
  const ticks = [lo, lo + span / 2, hi];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" onMouseLeave={() => setHover(null)}>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={dir === "rtl" ? P.r : P.l} x2={dir === "rtl" ? W - P.l : W - P.r} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeDasharray={i ? "3 4" : undefined} />
          <text x={dir === "rtl" ? W - 4 : 4} y={y(t) + 4} fontSize="11" fill="var(--text-3)" textAnchor={dir === "rtl" ? "end" : "start"}>{format(t)}</text>
        </g>
      ))}
      {series[0].points.map((p, i) => (
        <g key={i}>
          <rect x={x(i) - (W / n) / 2} y={0} width={W / n} height={H} fill="transparent" onMouseEnter={() => setHover(i)} />
          {(i === 0 || i === n - 1 || n <= 8) && <text x={x(i)} y={H - 6} fontSize="11" fill="var(--text-3)" textAnchor="middle">{p.label}</text>}
        </g>
      ))}
      {series.map((s) => {
        const pts = s.points.map((p, i) => (p.value === null ? null : `${x(i)},${y(p.value)}`)).filter(Boolean);
        return (
          <g key={s.name}>
            <polyline points={pts.join(" ")} fill="none" stroke={s.color} strokeWidth="2.2" strokeLinejoin="round" strokeLinecap="round" />
            {s.points.map((p, i) => p.value !== null && <circle key={i} cx={x(i)} cy={y(p.value)} r={hover === i ? 4.5 : 3} fill={s.color} />)}
          </g>
        );
      })}
      {hover !== null && (
        <g pointerEvents="none">
          <line x1={x(hover)} x2={x(hover)} y1={P.t} y2={H - P.b} stroke="var(--border-strong)" />
          {series.map((s, k) => s.points[hover].value !== null && (
            <text key={s.name} x={x(hover)} y={P.t + 12 + k * 14} fontSize="11.5" fontWeight="600" fill={s.color} textAnchor="middle">
              {format(s.points[hover].value as number)}
            </text>
          ))}
        </g>
      )}
    </svg>
  );
}

export function BarChart({ data, height = 170, format = (v: number) => String(v), color = "var(--chart-1)" }: {
  data: { label: string; value: number }[]; height?: number; format?: (v: number) => string; color?: string;
}) {
  const { dir } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  if (!data.length) return <div className="empty">–</div>;
  const W = 560, H = height, P = { t: 18, b: 24, s: 6 };
  const max = Math.max(...data.map((d) => d.value), 1);
  const bw = (W - P.s * 2) / data.length;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" onMouseLeave={() => setHover(null)}>
      <line x1={0} x2={W} y1={H - P.b} y2={H - P.b} stroke="var(--border)" />
      {data.map((d, i) => {
        const h = (d.value / max) * (H - P.t - P.b);
        const xi = dir === "rtl" ? W - P.s - (i + 1) * bw : P.s + i * bw;
        return (
          <g key={i} onMouseEnter={() => setHover(i)}>
            <rect x={xi + bw * 0.18} y={H - P.b - h} width={bw * 0.64} height={Math.max(h, 1)} rx="3" fill={color} opacity={hover === null || hover === i ? 1 : 0.55} />
            {(data.length <= 12) && <text x={xi + bw / 2} y={H - 7} fontSize="11" fill="var(--text-3)" textAnchor="middle">{d.label}</text>}
            {hover === i && <text x={xi + bw / 2} y={H - P.b - h - 5} fontSize="11.5" fontWeight="600" fill="var(--text)" textAnchor="middle">{format(d.value)}</text>}
          </g>
        );
      })}
    </svg>
  );
}

/** Horizontal comparison of three scenario levels (conservative / base / optimistic). */
export function LevelBars({ values, format }: { values: { label: string; value: number }[]; format: (v: number) => string }) {
  const max = Math.max(...values.map((v) => Math.abs(v.value)), 1);
  const colors = ["var(--chart-3)", "var(--chart-1)", "var(--chart-2)"];
  return (
    <div className="stack" style={{ gap: 8 }}>
      {values.map((v, i) => (
        <div key={v.label} style={{ display: "grid", gridTemplateColumns: "96px 1fr 92px", gap: 10, alignItems: "center" }}>
          <span className="small muted">{v.label}</span>
          <div style={{ height: 14, background: "var(--surface-2)", borderRadius: 4, overflow: "hidden" }}>
            <div style={{ width: `${(Math.abs(v.value) / max) * 100}%`, height: "100%", background: v.value < 0 ? "var(--bad)" : colors[i], borderRadius: 4 }} />
          </div>
          <span className="num small" style={{ textAlign: "end", fontWeight: 600, color: v.value < 0 ? "var(--bad)" : undefined }}>{format(v.value)}</span>
        </div>
      ))}
    </div>
  );
}
