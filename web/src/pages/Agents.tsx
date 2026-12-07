import { Link, useNavigate } from "react-router-dom";
import { api, type AgentSummary, type Run } from "../api";
import { useLive } from "../live";
import { ago, Budget, ErrorBox, Loading, RiskBadge, FallbackBadge, Status, useAction, useData } from "../ui";
import { locale, t } from "../i18n";

export function AgentActions({ agent, onDone }: { agent: AgentSummary; onDone: () => void }) {
  const [run, busy] = useAction();
  const paused = agent.status.phase === "paused";
  const stop = (e: React.MouseEvent) => e.stopPropagation();
  return (
    <div className="row" onClick={stop}>
      <button disabled={busy || paused} title={paused ? t("Agent en pause") : t("Lancer un run maintenant")}
        onClick={async () => { await run(() => api<Run>(`/v1/agents/${agent.name}/runs`, { method: "POST" }), (r) => t("Run #{id} lancé pour {agent}", { id: r.id, agent: agent.name })); onDone(); }}>
        {t("Lancer")}
      </button>
      {paused ? (
        <button disabled={busy}
          onClick={async () => { await run(() => api<{ warning: string | null }>(`/v1/agents/${agent.name}/resume`, { method: "POST" }), (r) => r.warning ?? t("{agent} relancé", { agent: agent.name })); onDone(); }}>
          {t("Reprendre")}
        </button>
      ) : (
        <button disabled={busy}
          onClick={async () => { await run(() => api(`/v1/agents/${agent.name}/pause`, { method: "POST" }), t("{agent} en pause", { agent: agent.name })); onDone(); }}>
          {t("Pause")}
        </button>
      )}
    </div>
  );
}

export default function AgentsPage() {
  const nav = useNavigate();
  const live = useLive();
  const agents = useData(() => api<{ items: AgentSummary[] }>("/v1/agents"), [live.version], 15000);
  const runs = useData(() => api<{ items: Run[] }>("/v1/runs", { query: { limit: 100 } }), [live.version]);
  const lastRun = (name: string) => runs.data?.items.find((r) => r.agent === name);
  const items = agents.data?.items ?? [];
  const spent = items.reduce((s, a) => s + a.budget.spentTodayEur, 0);
  const paused = items.filter((a) => a.status.phase === "paused").length;

  return (
    <>
      <div className="head">
        <h1>{t("Agents")}</h1>
        <div className="row muted">
          <span>{t("{n} agent(s)", { n: items.length })}</span>·<span>{t("{n} en pause", { n: paused })}</span>·<span>{t("dépensé aujourd'hui :")} <b>{spent.toLocaleString(locale, { style: "currency", currency: "EUR", maximumFractionDigits: 4 })}</b></span>
          {paused > 0 && (
            <ResumeAll onDone={agents.reload} />
          )}
          <Link className="btn primary" to="/nouveau/agents">{t("Nouvel agent")}</Link>
        </div>
      </div>
      <ErrorBox error={agents.error} />
      {!agents.data ? <Loading /> : items.length === 0 ? (
        <div className="card empty">{t("Aucun agent.")} <Link to="/nouveau/agents">{t("Crée le premier")}</Link>{t(", ou installe un agent depuis le")} <Link to="/catalogue">{t("Catalogue")}</Link>.</div>
      ) : (
        <div className="card" style={{ padding: 0 }}>
          <table>
            <thead><tr><th>{t("Agent")}</th><th>{t("Statut")}</th><th>{t("Risque")}</th><th>{t("Modèle")}</th><th>{t("Déclenchement")}</th><th>{t("Coût du jour")}</th><th>{t("Dernier run")}</th><th /></tr></thead>
            <tbody>
              {items.map((a) => {
                const r = lastRun(a.name);
                return (
                  <tr key={a.name} className="click" onClick={() => nav(`/agents/${a.name}`)}>
                    <td><b>{a.name}</b><div className="small muted">{a.tools.join(", ") || t("aucun outil")}</div></td>
                    <td><Status value={a.status.phase} title={a.status.reason} /></td>
                    <td><RiskBadge grade={a.risk?.grade} points={a.risk?.points} /></td>
                    <td className="mono small">{a.model}{a.modelOverride && <div className="muted" title={t("Remplacé sans redéploiement (gsn set model)")}>{t("au lieu de {model}", { model: a.modelOverride.declared })}</div>}{a.fallback && <div><FallbackBadge fb={a.fallback} /></div>}</td>
                    <td className="small">{a.schedule ? <code>{a.schedule}</code> : <span className="muted">{t("manuel")}</span>}</td>
                    <td style={{ width: 150 }}><Budget spent={a.budget.spentTodayEur} cap={a.budget.maxCostPerDayEur} /></td>
                    <td className="small">{r ? <><Status value={r.status} /> <span className="muted">#{r.id} · {ago(r.queuedAt)}</span></> : <span className="muted">–</span>}</td>
                    <td><AgentActions agent={a} onDone={() => { agents.reload(); runs.reload(); }} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function ResumeAll({ onDone }: { onDone: () => void }) {
  const [run, busy] = useAction();
  return (
    <button disabled={busy} onClick={async () => {
      if (!window.confirm(t("Relancer tous les agents en pause ?"))) return;
      await run(() => api<{ resumed: string[] }>("/v1/agents/resume-all", { method: "POST" }), (r) => t("{n} agent(s) relancé(s)", { n: r.resumed.length }));
      onDone();
    }}>{t("Tout reprendre")}</button>
  );
}
