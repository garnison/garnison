import { Link } from "react-router-dom";
import { api, type AuditEvent } from "../api";
import { BarChart, Tile } from "../chart";
import { useLive } from "../live";
import { ago, ErrorBox, eur, Loading, useData, when } from "../ui";
import { locale, t as tr } from "../i18n";

interface Day { day: string; cost: number; modelCalls: number; tokens: number; runsOk: number; runsFailed: number; toolCalls: number; denied: number }
interface Overview {
  agents: { total: number; running: number; paused: number; failed: number; pending: number };
  runs: { running: number; queued: number };
  today: Day; yesterday: Day | null;
  capTotalEur: number; pendingApprovals: number;
  series: Day[];
  topAgents: { agent: string; costEur: number }[];
  attention: { agent: string | null; level: "critical" | "warning"; message: string; runId?: number; approval?: number }[];
  upcoming: { agent: string; at: string; schedule: string }[];
}

const short = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString(locale, { day: "2-digit", month: "2-digit" });
const long = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });

function delta(now: number, before: number | undefined, fmt: (v: number) => string) {
  if (before === undefined) return null;
  if (before === 0 && now === 0) return tr("comme hier");
  const d = now - before;
  if (d === 0) return tr("comme hier");
  return tr("{delta} par rapport à hier", { delta: `${d > 0 ? "+" : "−"}${fmt(Math.abs(d))}` });
}

export default function OverviewPage() {
  const live = useLive();
  const o = useData(() => api<Overview>("/v1/overview", { query: { days: 14 } }), [live.version], 60000);
  const recent = useData(() => api<{ items: AuditEvent[] }>("/v1/audit", { query: { since: "24h", limit: 400 } }), [live.version]);
  if (o.error) return <ErrorBox error={o.error} />;
  if (!o.data) return <Loading />;
  const d = o.data, t = d.today, y = d.yesterday ?? undefined;
  const capPct = d.capTotalEur > 0 ? Math.min(100, (t.cost / d.capTotalEur) * 100) : 0;
  const events = [...(recent.data?.items ?? [])]
    .filter((e) => !["tool.call", "model.call"].includes(e.kind))
    .sort((a, b) => b.ts.localeCompare(a.ts)).slice(0, 8);
  const runsToday = t.runsOk + t.runsFailed;
  const n = (v: number) => v.toLocaleString(locale);

  return (
    <>
      <div className="head">
        <h1>{tr("Vue d'ensemble")}</h1>
        <span className="small muted">{new Date().toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" })} · {tr("mise à jour en direct")}</span>
      </div>

      <div className="tiles">
        <Tile label={tr("Agents")} to="/agents" value={<>{d.agents.running}<span className="muted" style={{ fontSize: 16 }}> {tr("/ {n} en marche", { n: d.agents.total })}</span></>}
          sub={[d.agents.paused && tr("{n} en pause", { n: d.agents.paused }), d.agents.failed && tr("{n} en échec", { n: d.agents.failed }), d.agents.pending && tr("{n} en attente", { n: d.agents.pending })].filter(Boolean).join(" · ") || tr("tous opérationnels")}
          tone={d.agents.failed ? "bad" : d.agents.paused ? "warn" : undefined} />
        <Tile label={tr("Coût du jour")} to="/audit" value={eur(t.cost)} sub={<>{tr("sur {cap} de plafond cumulé", { cap: eur(d.capTotalEur) })} · {delta(t.cost, y?.cost, eur) ?? ""}</>}>
          <div className="meter" title={tr("{pct} % du plafond cumulé", { pct: capPct.toFixed(0) })}><div style={{ width: `${capPct}%` }} /></div>
        </Tile>
        <Tile label={tr("Runs aujourd'hui")} value={n(runsToday)}
          sub={<>{tr("{n} réussi(s)", { n: t.runsOk })}{t.runsFailed > 0 && <span className="c-bad"> · {tr("{n} en échec", { n: t.runsFailed })}</span>}{d.runs.running > 0 && ` · ${tr("{n} en cours", { n: d.runs.running })}`}{d.runs.queued > 0 && ` · ${tr("{n} en file", { n: d.runs.queued })}`}</>}
          tone={t.runsFailed ? "bad" : undefined} />
        <Tile label={tr("Appels de modèle")} value={n(t.modelCalls)} sub={<>{tr("{n} tokens", { n: n(t.tokens) })} · {delta(t.modelCalls, y?.modelCalls, n) ?? ""}</>} />
        <Tile label={tr("Appels d'outils")} to="/audit" value={n(t.toolCalls)} sub={t.denied ? <span className="c-bad">{tr("{n} refusé(s) par la passerelle", { n: t.denied })}</span> : tr("aucun refus")} />
        <Tile label={tr("Approbations")} to="/approbations" value={n(d.pendingApprovals)} sub={d.pendingApprovals ? tr("en attente de ta décision") : tr("rien en attente")} tone={d.pendingApprovals ? "warn" : undefined} />
      </div>

      <div className="grid2">
        <div className="card">
          <h2>{tr("Coût par jour")}</h2>
          <BarChart data={d.series.map((x) => ({ label: short(x.day), title: long(x.day), values: { cost: x.cost } }))}
            series={[{ key: "cost", label: tr("Coût"), color: "var(--series-1)" }]} format={(v) => eur(v)}
            axisFormat={(v) => `${v.toLocaleString("fr-FR", { maximumFractionDigits: v && v < 0.1 ? 3 : 2 })} €`} />
        </div>
        <div className="card">
          <h2>{tr("Runs par jour")}</h2>
          <BarChart legend data={d.series.map((x) => ({ label: short(x.day), title: long(x.day), values: { ok: x.runsOk, ko: x.runsFailed } }))}
            series={[{ key: "ok", label: tr("réussis"), color: "var(--series-1)" }, { key: "ko", label: tr("en échec"), color: "var(--status-critical)" }]}
            integer format={(v) => String(Math.round(v))} />
        </div>
      </div>

      <div className="grid2">
        <div className="card">
          <h2>{tr("À regarder")}</h2>
          {d.attention.length === 0 ? <div className="muted">✓ {tr("Rien à signaler : aucun échec, aucune pause, aucune demande en attente.")}</div> : (
            <ul className="attention">
              {d.attention.map((a, i) => (
                <li key={i}>
                  <span className={`badge ${a.level === "critical" ? "c-bad" : "c-warn"}`}>{a.level === "critical" ? tr("critique") : tr("attention")}</span>
                  <span>
                    {a.agent && <><Link to={`/agents/${a.agent}`}><b>{a.agent}</b></Link> — </>}
                    {a.runId ? <Link to={`/runs/${a.runId}`}>{a.message}</Link> : a.approval ? <Link to="/approbations">{a.message}</Link> : a.message}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="card">
          <h2>{tr("Prochains runs planifiés")}</h2>
          {d.upcoming.length === 0 ? <div className="muted">{tr("Aucun agent planifié actif.")}</div> : (
            <table><tbody>
              {d.upcoming.map((u) => (
                <tr key={u.agent}><td><Link to={`/agents/${u.agent}`}><b>{u.agent}</b></Link></td><td className="small">{when(u.at)}</td><td className="small muted">{ago(u.at)}</td><td className="small mono muted">{u.schedule}</td></tr>
              ))}
            </tbody></table>
          )}
          <h2 style={{ marginTop: 18 }}>{tr("Coût du jour par agent")}</h2>
          {d.topAgents.length === 0 ? <div className="muted">{tr("Aucune dépense aujourd'hui.")}</div> : (
            <table><tbody>
              {d.topAgents.map((a) => (
                <tr key={a.agent}>
                  <td><Link to={`/agents/${a.agent}`}>{a.agent}</Link></td>
                  <td style={{ width: "45%" }}><div className="meter" style={{ marginTop: 6 }}><div style={{ width: `${t.cost ? (a.costEur / t.cost) * 100 : 0}%` }} /></div></td>
                  <td className="num small">{eur(a.costEur)}</td>
                </tr>
              ))}
            </tbody></table>
          )}
        </div>
      </div>

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}><h2>{tr("Activité récente")}</h2><Link className="small" to="/audit">{tr("tout l'audit")} →</Link></div>
        {events.length === 0 ? <div className="muted">{tr("Rien dans les dernières 24 h.")}</div> : (
          <table><tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <td className="small mono muted" style={{ width: 120 }}>{when(e.ts)}</td>
                <td className="small">{e.agent ? <Link to={`/agents/${e.agent}`}>{e.agent}</Link> : <span className="muted">{e.actor}</span>}</td>
                <td className="small"><code>{e.kind}</code> {e.target ?? e.action ?? ""}</td>
                <td className={`small ${e.result === "ok" ? "c-ok" : e.result === "denied" ? "c-bad" : "c-warn"}`}>{e.result}</td>
                <td className="small">{e.runId && <Link to={`/runs/${e.runId}`}>#{e.runId}</Link>}</td>
              </tr>
            ))}
          </tbody></table>
        )}
      </div>
    </>
  );
}
