// Barres verticales (simples ou empilées) en SVG, avec infobulle et vue tableau.
// Règles : traits fins, extrémité arrondie (4 px) côté valeur et base droite, 2 px d'écart
// entre segments empilés, grille discrète, une seule échelle, couleurs par rôle (variables CSS).
import { useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { t } from "./i18n";

export interface Series { key: string; label: string; color: string }
export interface Datum { label: string; title: string; values: Record<string, number> }

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}

/** Rectangle dont seuls les deux coins du haut sont arrondis. */
function topRounded(x: number, y: number, w: number, h: number, r: number): string {
  const rr = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
}

export function BarChart({ data, series, format, axisFormat, integer, height = 180, legend }: {
  data: Datum[]; series: Series[]; format: (v: number) => string; axisFormat?: (v: number) => string;
  integer?: boolean; height?: number; legend?: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const W = 640, H = height, padL = 44, padB = 22, padT = 8, padR = 4;
  const totals = data.map((d) => series.reduce((s, x) => s + (d.values[x.key] || 0), 0));
  const max = useMemo(() => {
    const m = niceMax(Math.max(...totals, 0));
    return integer ? Math.max(2, Math.ceil(m / 2) * 2) : m; // comptages : moitié entière
  }, [totals, integer]);
  const plotW = W - padL - padR, plotH = H - padB - padT;
  const step = plotW / data.length;
  const barW = Math.max(4, Math.min(28, step * 0.62));
  const y = (v: number) => padT + plotH - (v / max) * plotH;
  const ticks = [0, max / 2, max];
  const every = Math.ceil(data.length / 7);

  return (
    <div className="viz" ref={box}>
      {legend && (
        <div className="viz-legend">
          {series.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}
        </div>
      )}
      <div style={{ position: "relative" }}>
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={t("Graphique en barres (voir le tableau)")}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={padL} x2={W - padR} y1={y(t)} y2={y(t)} className="viz-grid" />
              <text x={padL - 6} y={y(t) + 4} textAnchor="end" className="viz-axis">{(axisFormat ?? format)(t)}</text>
            </g>
          ))}
          {data.map((d, i) => {
            const x = padL + i * step + (step - barW) / 2;
            let acc = 0;
            const segs = series.map((s) => {
              const v = d.values[s.key] || 0;
              const seg = { s, v, base: acc };
              acc += v;
              return seg;
            }).filter((g) => g.v > 0);
            return (
              <g key={d.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <rect x={padL + i * step} y={padT} width={step} height={plotH} fill="transparent" />
                {segs.map((g, j) => {
                  const top = y(g.base + g.v), bottom = y(g.base);
                  const gap = j > 0 ? 2 : 0; // 2 px de fond entre segments
                  const h = Math.max(1, bottom - top - gap);
                  const last = j === segs.length - 1;
                  return last
                    ? <path key={g.s.key} d={topRounded(x, top, barW, h, 4)} fill={g.s.color} opacity={hover === null || hover === i ? 1 : 0.45} />
                    : <rect key={g.s.key} x={x} y={top} width={barW} height={h} fill={g.s.color} opacity={hover === null || hover === i ? 1 : 0.45} />;
                })}
                {i % every === (data.length - 1) % every && (
                  <text x={x + barW / 2} y={H - 6} textAnchor="middle" className="viz-axis">{d.label}</text>
                )}
              </g>
            );
          })}
          <line x1={padL} x2={W - padR} y1={y(0)} y2={y(0)} className="viz-base" />
        </svg>
        {hover !== null && (
          <div className="viz-tip" style={{ left: `${((padL + hover * step + step / 2) / W) * 100}%` }}>
            <b>{data[hover].title}</b>
            {series.map((s) => (
              <div key={s.key} className="row" style={{ gap: 6 }}>
                <i style={{ background: s.color }} /> {s.label} : <b>{format(data[hover].values[s.key] || 0)}</b>
              </div>
            ))}
          </div>
        )}
      </div>
      <details className="viz-table">
        <summary>{t("Voir en tableau")}</summary>
        <table>
          <thead><tr><th>{t("Jour")}</th>{series.map((s) => <th key={s.key} className="num">{s.label}</th>)}</tr></thead>
          <tbody>{data.map((d) => <tr key={d.label}><td>{d.title}</td>{series.map((s) => <td key={s.key} className="num">{format(d.values[s.key] || 0)}</td>)}</tr>)}</tbody>
        </table>
      </details>
    </div>
  );
}

export function Tile({ label, value, sub, tone, to, children }: {
  label: string; value: ReactNode; sub?: ReactNode; tone?: "ok" | "warn" | "bad"; to?: string; children?: ReactNode;
}) {
  const body = (
    <>
      <div className="tile-label">{label}</div>
      <div className={`tile-value ${tone ? `c-${tone}` : ""}`}>{value}</div>
      {sub && <div className="tile-sub">{sub}</div>}
      {children}
    </>
  );
  return to ? <Link className="tile card" to={to}>{body}</Link> : <div className="tile card">{body}</div>;
}
