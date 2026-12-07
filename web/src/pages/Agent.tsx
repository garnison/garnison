import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { stringify } from "yaml";
import { api, type AgentDetail, type AuditEvent, type Run } from "../api";
import { useLive } from "../live";
import { ago, Budget, ErrorBox, eur, Loading, RiskBadge, FallbackBadge, riskLabel, Status, tokens, useAction, useData } from "../ui";
import { AgentActions } from "./Agents";
import { AuditTable } from "./Audit";
import Versions from "./Versions";
import Chat from "./Chat";
import Schedule from "./Schedule";
import { locale, t as tr } from "../i18n";

function PublicStatusCard({ agent, current, onSaved }: { agent: string; current?: { enabled?: boolean; name?: string | null; description?: string | null }; onSaved: () => void }) {
  const [enabled, setEnabled] = useState(!!current?.enabled);
  const [name, setName] = useState(current?.name ?? "");
  const [description, setDescription] = useState(current?.description ?? "");
  const [act, busy] = useAction();
  const dirty = enabled !== !!current?.enabled || name !== (current?.name ?? "") || description !== (current?.description ?? "");
  return (
    <div className="card" style={{ gridColumn: "1 / -1" }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>{tr("Page de statut publique")}</h2>
        <a className="small" href="/status" target="_blank" rel="noreferrer">{tr("Voir la page")} ↗</a>
      </div>
      <p className="small muted" style={{ margin: "4px 0 10px" }}>
        {tr("Désactivée par défaut. Publié, l'agent n'y montre que son nom public, son état et sa disponibilité sur 30 jours : ni nom interne, ni outils, ni coûts, ni journaux.")}
      </p>
      <div className="form">
        <label className="row small" style={{ gap: 6 }}><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> {tr("Publier cet agent")}</label>
        <label className="field">{tr("Nom public")}<input value={name} maxLength={60} placeholder={tr("ex. Veille infrastructure")} onChange={(e) => setName(e.target.value)} /></label>
        <label className="field">{tr("Description publique (facultative)")}<input value={description} maxLength={200} onChange={(e) => setDescription(e.target.value)} /></label>
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="primary" disabled={busy || !dirty || (enabled && !name.trim())}
          onClick={async () => {
            const ok = await act(() => api(`/v1/agents/${agent}/public-status`, { method: "PUT", body: { enabled, name, description } }),
              enabled ? tr("Agent publié sur la page de statut") : tr("Agent retiré de la page de statut"));
            if (ok) onSaved();
          }}>{tr("Enregistrer")}</button>
        {enabled && !name.trim() && <span className="small c-warn">{tr("Un nom public est obligatoire.")}</span>}
      </div>
    </div>
  );
}

export function RunsTable({ runs }: { runs: Run[] }) {
  if (!runs.length) return <div className="empty">{tr("Aucun run.")}</div>;
  return (
    <table>
      <thead><tr><th>{tr("Run")}</th><th>{tr("Statut")}</th><th>{tr("Déclenchement")}</th><th>{tr("Début")}</th><th className="num">{tr("Durée")}</th><th className="num">{tr("Tokens")}</th><th className="num">{tr("Outils")}</th><th className="num">{tr("Coût")}</th></tr></thead>
      <tbody>
        {runs.map((r) => (
          <tr key={r.id}>
            <td><Link to={`/runs/${r.id}`}>#{r.id}</Link>{r.resumes > 0 && <span className="small muted"> · {tr("{n} reprise(s)", { n: r.resumes })}</span>}</td>
            <td><Status value={r.status} title={r.error} /></td>
            <td className="small">{{ manual: tr("manuel"), schedule: tr("planifié"), chat: tr("chat"), bench: tr("banc d'essai"), api: `API${r.client ? ` (${r.client})` : ""}` }[r.trigger]}</td>
            <td className="small">{ago(r.startedAt ?? r.queuedAt)}</td>
            <td className="num small">{r.durationSeconds != null ? `${r.durationSeconds} s` : "–"}</td>
            <td className="num small">{tokens(r.usage)}</td>
            <td className="num small">{r.usage.toolCalls}</td>
            <td className="num small">{eur(r.costEur)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function AgentPage() {
  const { name = "" } = useParams();
  const live = useLive();
  const nav = useNavigate();
  const [act, acting] = useAction();
  const [tab, setTab] = useState<"apercu" | "chat" | "runs" | "yaml" | "versions" | "audit">("apercu");
  const agent = useData(() => api<AgentDetail>(`/v1/agents/${name}`), [name, live.version]);
  const runs = useData(() => api<{ items: Run[] }>("/v1/runs", { query: { agent: name, limit: 50 } }), [name, live.version]);
  const audit = useData(
    () => (tab === "audit" ? api<{ items: AuditEvent[] }>("/v1/audit", { query: { agent: name, since: "7d", limit: 500 } }) : Promise.resolve(null)),
    [name, tab, live.version],
  );
  const a = agent.data;
  if (agent.error) return <ErrorBox error={agent.error} />;
  if (!a) return <Loading />;
  const spec = a.manifest.spec ?? {};
  const running = runs.data?.items.find((r) => r.status === "running");
  const gated: string[] = spec.approval?.required_for ?? [];

  return (
    <>
      <div className="head">
        <div>
          <div className="small muted"><Link to="/agents">{tr("Agents")}</Link> /</div>
          <h1>{a.name} <Status value={a.status.phase} /></h1>
          <div className="small muted">{a.status.reason}</div>
        </div>
        <div className="row">
          <AgentActions agent={a} onDone={() => { agent.reload(); runs.reload(); }} />
          <Link className="btn" to={`/modifier/agents/${a.name}`}>{tr("Modifier")}</Link>
          <button className="danger" disabled={acting} onClick={async () => {
            if (window.prompt(tr("Supprimer l'agent {name} ? Son conteneur est arrêté ; l'historique (runs, audit) est conservé. Tape son nom :", { name: a.name })) !== a.name) return;
            if (await act(() => api(`/v1/agents/${a.name}`, { method: "DELETE" }), tr("Agent {name} supprimé", { name: a.name }))) nav("/agents");
          }}>{tr("Supprimer")}</button>
        </div>
      </div>
      {running && (
        <div className="banner ok"><span className="dot-live" /> {tr("Run")} <Link to={`/runs/${running.id}`}>#{running.id}</Link> {tr("en cours depuis {d}", { d: ago(running.startedAt) })} — <Link to={`/runs/${running.id}`}>{tr("suivre en direct")}</Link></div>
      )}
      <div className="tabs" role="tablist">
        {([["apercu", tr("Aperçu")], ["chat", tr("Chat")], ["runs", tr("Runs")], ["yaml", tr("Configuration")], ["versions", tr("Versions")], ["audit", tr("Audit")]] as const).map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{label}</button>
        ))}
      </div>

      {tab === "apercu" && (
        <div className="grid2">
          <div className="card">
            <h2>{tr("En bref")}</h2>
            <div className="kv">
              <div>{tr("Modèle")}</div><div className="mono">{a.effective.model.name}{a.fallback && <div><FallbackBadge fb={a.fallback} /></div>}{a.effective.model.refusal && <div className="c-bad">{a.effective.model.refusal}</div>}</div>
              <div>{tr("Coût du jour")}</div><div><Budget spent={a.budget.spentTodayEur} cap={a.budget.maxCostPerDayEur} /><span className="small muted">{tr("plafond : {source}", { source: a.effective.maxCostPerDaySource })}</span></div>
              <div>{tr("Déclenchement")}</div><div>{a.schedule ? <code>{a.schedule}</code> : tr("manuel")}</div>
              <div>{tr("Réseau")}</div><div><code>{a.effective.network.mode}</code>{a.effective.network.refusal && <div className="c-bad">{a.effective.network.refusal}</div>}</div>
              <div>{tr("Checkpoints")}</div><div>{spec.checkpoint?.every ?? "tool_call"} · {tr("{n} gardés", { n: spec.checkpoint?.retain ?? 10 })} · {tr("{n} reprises max", { n: spec.checkpoint?.maxResumes ?? 3 })}</div>
              <div>{tr("Limites")}</div><div className="small">{spec.limits?.timeout ?? "15m"} · {tr("{n} appels", { n: spec.limits?.maxToolCallsPerRun ?? 50 })} · {tr("{n} tokens", { n: (spec.limits?.maxTokensPerRun ?? 200000).toLocaleString(locale) })} · {tr("boucle à {n}", { n: spec.limits?.maxRepeatedCalls ?? 3 })}</div>
              <div>{tr("Policies")}</div><div>{a.effective.policies.length ? a.effective.policies.join(", ") : <span className="muted">{tr("aucune")}</span>}</div>
              <div>{tr("Génération")}</div><div>{a.generation} · {tr("modifié {d}", { d: ago(a.updatedAt) })}</div>
            </div>
          </div>
          <div className="card">
            <h2>{tr("Droits effectifs")}</h2>
            {a.effective.tools.length === 0 ? <div className="muted">{tr("Aucun outil.")}</div> : (
              <table>
                <tbody>
                  {a.effective.tools.map((t) => (
                    <tr key={t.tool}>
                      <td><b>{t.tool}</b>{t.problem && <div className="small c-bad">{t.problem}</div>}</td>
                      <td>
                        {t.allowed.map((x) => <span key={x} className={`chip ${gated.includes(x) ? "warn" : "ok"}`} title={gated.includes(x) ? tr("Soumise à approbation") : tr("Autorisée")}>{x}</span>)}
                        {Object.entries(t.denied).map(([x, why]) => <span key={x} className="chip bad" title={why}>{x}</span>)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div className="small muted" style={{ marginTop: 8 }}>
              <span className="chip ok">{tr("autorisée")}</span><span className="chip warn">{tr("sur approbation")}</span><span className="chip bad">{tr("refusée par policy")}</span>
            </div>
          </div>
          {a.risk && (
            <div className="card" style={{ gridColumn: "1 / -1" }}>
              <div className="row" style={{ gap: 14, alignItems: "center" }}>
                <RiskBadge grade={a.risk.grade} points={a.risk.points} big />
                <div>
                  <h2 style={{ margin: 0 }}>{tr("Risque : {label}", { label: riskLabel(a.risk.grade) })}</h2>
                  <div className="small muted">{tr("{n} point(s) · barème : écriture sans approbation +8 (suppression +12), avec approbation +2, lecture +1, réseau open +15, secret d'outil +3, planifié +3, gros budget +5/+10", { n: a.risk.points })}</div>
                </div>
              </div>
              {a.risk.details.length > 0 && (
                <table style={{ marginTop: 10 }}>
                  <thead><tr><th className="num">{tr("Points")}</th><th>{tr("Pourquoi")}</th><th>{tr("Catégorie")}</th></tr></thead>
                  <tbody>{a.risk.details.map((d, i) => <tr key={i}><td className="num">+{d.points}</td><td>{d.reason}</td><td className="small muted">{d.category}</td></tr>)}</tbody>
                </table>
              )}
            </div>
          )}
          <Schedule agent={a.name} onChanged={agent.reload} />
          <PublicStatusCard key={JSON.stringify(spec.publicStatus ?? {})} agent={a.name} current={spec.publicStatus} onSaved={agent.reload} />
          <div className="card" style={{ gridColumn: "1 / -1" }}>
            <h2>{tr("Derniers runs")}</h2>
            <RunsTable runs={(runs.data?.items ?? []).slice(0, 8)} />
          </div>
        </div>
      )}
      {tab === "runs" && <div className="card" style={{ padding: 0 }}><RunsTable runs={runs.data?.items ?? []} /></div>}
      {tab === "yaml" && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <span className="muted small">{tr("Manifeste stocké (valeurs par défaut comprises).")} <Link to={`/modifier/agents/${a.name}`}>{tr("Modifier")}</Link> {tr("(formulaire ou YAML).")}</span>
            <button onClick={() => navigator.clipboard.writeText(stringify(a.manifest))}>{tr("Copier")}</button>
          </div>
          <pre>{stringify(a.manifest)}</pre>
        </div>
      )}
      {tab === "chat" && <Chat agent={a.name} paused={a.status.phase === "paused"} />}
      {tab === "versions" && <Versions agent={a.name} current={a.generation} onRestored={agent.reload} />}
      {tab === "audit" && <div className="card" style={{ padding: 0 }}>{audit.data ? <AuditTable rows={audit.data.items} /> : <Loading />}</div>}
    </>
  );
}
