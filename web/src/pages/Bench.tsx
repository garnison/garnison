// Banc d'essai : la même tâche sur plusieurs modèles, et le moins cher qui réussit.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type AgentSummary } from "../api";
import { ErrorBox, eur, Loading, useAction, useData } from "../ui";
import { locale, t as tr } from "../i18n";

interface Result { model: string; runId: number; status: string; success: boolean | null; reason: string; costEur: number; latencyMs: number | null; tokens: number; toolCalls: number; output: string | null }
interface Bench { id: number; agent: string; task: { name?: string; input: string; expect: Record<string, unknown> }; createdAt: string; done: boolean; winner: string | null; results: Result[] }

export default function BenchPage() {
  const agents = useData(() => api<{ items: AgentSummary[] }>("/v1/agents"), []);
  const list = useData(() => api<{ items: Bench[] }>("/v1/benches"), []);
  const [agent, setAgent] = useState("");
  const [models, setModels] = useState("");
  const [input, setInput] = useState("");
  const [contains, setContains] = useState("");
  const [act, busy] = useAction();

  // Rafraîchit tant qu'un banc tourne.
  const running = list.data?.items.some((b) => !b.done);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(list.reload, 3000);
    return () => clearInterval(t);
  }, [running, list.reload]);

  useEffect(() => {
    const a = agents.data?.items.find((x) => x.name === agent) ?? agents.data?.items[0];
    if (a && !agent) { setAgent(a.name); setModels(a.model); }
  }, [agents.data, agent]);

  async function start() {
    const expect: Record<string, unknown> = {};
    const c = contains.split(",").map((x) => x.trim()).filter(Boolean);
    if (c.length) expect.contains = c;
    const ok = await act(() => api<Bench>(`/v1/agents/${agent}/bench`, { method: "POST", body: {
      models: models.split(",").map((x) => x.trim()).filter(Boolean), task: { input, expect },
    } }), (b) => tr("Banc #{id} lancé : {n} run(s) en file", { id: b.id, n: b.results.length }));
    if (ok) list.reload();
  }

  return (
    <>
      <div className="page-head">
        <h1>{tr("Bancs d'essai")}</h1>
        <p className="muted small">{tr("La même tâche, plusieurs modèles, sous les règles de l'agent. Le verdict désigne le moins cher qui réussit.")}</p>
      </div>
      <div className="card">
        <h2>{tr("Nouveau banc")}</h2>
        <div className="form bench-form">
          <label>{tr("Agent")}
            <select value={agent} onChange={(e) => { setAgent(e.target.value); setModels(agents.data?.items.find((a) => a.name === e.target.value)?.model ?? ""); }}>
              {agents.data?.items.map((a) => <option key={a.name} value={a.name}>{a.name}</option>)}
            </select>
          </label>
          <label>{tr("Modèles")} <span className="muted small">{tr("(séparés par des virgules)")}</span>
            <input value={models} onChange={(e) => setModels(e.target.value)} placeholder="anthropic/claude-haiku-5-5, ollama/qwen2.5:3b" />
          </label>
          <label className="wide">{tr("Tâche")}
            <textarea rows={3} value={input} onChange={(e) => setInput(e.target.value)} placeholder={tr("Combien de cibles Prometheus sont up ? Donne leurs noms.")} />
          </label>
          <label className="wide">{tr("Réussite si la réponse contient")} <span className="muted small">{tr("(facultatif, séparés par des virgules)")}</span>
            <input value={contains} onChange={(e) => setContains(e.target.value)} placeholder="prometheus, cadvisor" />
          </label>
        </div>
        <button className="primary" disabled={busy || !agent || !models.trim() || !input.trim()} onClick={start}>{tr("Lancer le banc")}</button>
        <span className="small muted" style={{ marginLeft: 10 }}>{tr("Un run par modèle, l'un après l'autre. Équivalent :")} <code>gsn bench {agent || "agent"} --models … --task task.yaml</code></span>
      </div>
      {list.error && <ErrorBox error={list.error} />}
      {!list.data ? <Loading /> : list.data.items.length === 0 ? <div className="card empty">{tr("Aucun banc pour l'instant.")}</div> :
        list.data.items.map((b) => <BenchCard key={b.id} b={b} />)}
    </>
  );
}

function BenchCard({ b }: { b: Bench }) {
  function exportJson() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(b, null, 2)], { type: "application/json" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: `banc-${b.id}.json` });
    a.click();
    URL.revokeObjectURL(url);
  }
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
        <div>
          <h2 style={{ margin: 0 }}>{tr("Banc #{id}", { id: b.id })} · <Link to={`/agents/${b.agent}`}>{b.agent}</Link></h2>
          <div className="small muted">« {b.task.input} »{expectText(b.task.expect) && <> · {tr("attendu :")} {expectText(b.task.expect)}</>} · {new Date(b.createdAt).toLocaleString(locale)}</div>
        </div>
        <div className="row" style={{ gap: 8, alignItems: "center" }}>
          {b.done ? (b.winner ? <span className="chip ok">★ {tr("moins cher qui réussit :")} {b.winner}</span> : <span className="chip bad">{tr("aucun modèle n'a réussi")}</span>)
            : <span className="chip warn"><span className="dot-live" /> {tr("en cours")}</span>}
          <button className="small" onClick={exportJson}>{tr("Exporter JSON")}</button>
        </div>
      </div>
      <table style={{ marginTop: 10 }}>
        <thead><tr><th>{tr("Modèle")}</th><th>{tr("Résultat")}</th><th className="num">{tr("Coût")}</th><th className="num">{tr("Latence")}</th><th className="num">{tr("Tokens")}</th><th className="num">{tr("Outils")}</th><th>{tr("Run")}</th></tr></thead>
        <tbody>
          {b.results.map((r) => (
            <tr key={r.runId} className={r.model === b.winner ? "winner" : undefined}>
              <td className="mono small">{r.model === b.winner && "★ "}{r.model}</td>
              <td>{r.success === null ? <span className="muted">{r.reason}</span> : r.success ? <span className="c-ok">✓ {tr("réussi")}</span> : <span className="c-bad" title={r.reason}>✗ {r.reason.slice(0, 60)}</span>}</td>
              <td className="num">{eur(r.costEur)}</td>
              <td className="num">{r.latencyMs === null ? "–" : `${(r.latencyMs / 1000).toLocaleString(locale, { maximumFractionDigits: 1 })} s`}</td>
              <td className="num">{r.tokens.toLocaleString("fr-FR")}</td>
              <td className="num">{r.toolCalls}</td>
              <td><Link to={`/runs/${r.runId}`}>#{r.runId}</Link></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function expectText(e: Record<string, unknown> | undefined): string {
  if (!e) return "";
  const parts: string[] = [];
  if (Array.isArray(e.contains)) parts.push(tr("contient {x}", { x: (e.contains as string[]).join(", ") }));
  if (Array.isArray(e.notContains)) parts.push(tr("sans {x}", { x: (e.notContains as string[]).join(", ") }));
  if (e.regex) parts.push(tr("motif {x}", { x: e.regex as string }));
  if (e.maxToolCalls != null) parts.push(tr("≤ {n} appels d'outils", { n: e.maxToolCalls as number }));
  return parts.join(" · ");
}
