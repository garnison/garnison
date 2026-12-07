import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Approval } from "../api";
import { Markdown } from "../markdown";
import { ago, ErrorBox, eur, Loading, useAction, useData } from "../ui";
import { ApprovalCard } from "./Approvals";
import { locale, t as tr } from "../i18n";

interface Session { id: number; title: string | null; turns: number; costEur: number; updatedAt: string }
interface Ev { id?: number; runId: number; type: string; text?: string; tool?: string; args?: unknown; error?: boolean; approval?: number; status?: string; level?: string }
interface Turn { runId: number; status: string; input: string | null; output: string | null; error: string | null; costEur: number; tokens: number; events: Ev[]; models?: string[] }
interface ChatMeta { model: string | null; agentModel: string | null; modelOverride: unknown; modelChoices: string[]; costByModel: { model: string; costEur: number; calls: number; tokens: number }[] }

const ACTIVE = ["queued", "running"];

export default function Chat({ agent, paused }: { agent: string; paused: boolean }) {
  const list = useData(() => api<{ items: Session[] }>(`/v1/agents/${agent}/sessions`), [agent]);
  const [sid, setSid] = useState<number | null>(null);
  const [act, busy] = useAction();
  const current = sid ?? list.data?.items[0]?.id ?? null;

  async function create() {
    const s = await act(() => api<Session>(`/v1/agents/${agent}/sessions`, { method: "POST", body: {} }));
    if (s) { setSid(s.id); list.reload(); }
  }

  return (
    <div className="chat-layout">
      <div className="card chat-sessions">
        <button className="primary" style={{ width: "100%" }} disabled={busy} onClick={create}>{tr("Nouvelle conversation")}</button>
        {list.data?.items.length === 0 && <div className="small muted" style={{ marginTop: 10 }}>{tr("Aucune conversation.")}</div>}
        <ul>
          {list.data?.items.map((s) => (
            <li key={s.id}>
              <button className={`ghost ${s.id === current ? "on" : ""}`} onClick={() => setSid(s.id)}>
                <span>{s.title ?? tr("Conversation #{id}", { id: s.id })}</span>
                <span className="small muted">{tr("{n} tour(s)", { n: s.turns })} · {eur(s.costEur)} · {ago(s.updatedAt)}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      {current === null ? (
        <div className="card empty">{tr("Ouvre une conversation : l'agent répond avec ses outils, sous ses règles habituelles (droits, budget, approbations), et tout est tracé dans l'audit.")}</div>
      ) : (
        <Conversation key={current} sid={current} paused={paused} onTurn={list.reload} />
      )}
    </div>
  );
}

function Conversation({ sid, paused, onTurn }: { sid: number; paused: boolean; onTurn: () => void }) {
  const [turns, setTurns] = useState<Turn[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [act, sending] = useAction();
  const end = useRef<HTMLDivElement>(null);
  const lastEvent = useRef(0);
  const [meta, setMeta] = useState<ChatMeta | null>(null);
  const [modelErr, setModelErr] = useState<string | null>(null);
  const loadMeta = () => api<ChatMeta & { exchanges: Turn[] }>(`/v1/sessions/${sid}`).then((c) => {
    setMeta(c);
    setTurns((ts) => (ts ?? c.exchanges).map((t) => ({ ...t, models: c.exchanges.find((x) => x.runId === t.runId)?.models ?? t.models })));
  });

  useEffect(() => {
    let es: EventSource | null = null;
    api<ChatMeta & { exchanges: Turn[] }>(`/v1/sessions/${sid}`).then((c) => {
      setTurns(c.exchanges);
      setMeta(c);
      lastEvent.current = Math.max(0, ...c.exchanges.flatMap((t) => t.events.map((e) => e.id ?? 0)));
      es = new EventSource(`/v1/sessions/${sid}/stream?after=${lastEvent.current}`, { withCredentials: true });
      es.addEventListener("chat", (m) => {
        const e = JSON.parse((m as MessageEvent).data) as Ev & Partial<Turn>;
        setTurns((ts) => {
          const list = [...(ts ?? [])];
          let t = list.find((x) => x.runId === e.runId);
          if (!t) { t = { runId: e.runId, status: "queued", input: null, output: null, error: null, costEur: 0, tokens: 0, events: [] }; list.push(t); }
          const i = list.indexOf(t);
          if (e.type === "status") list[i] = { ...t, status: e.status!, input: e.input ?? t.input, output: e.output ?? t.output, error: e.error ?? t.error };
          else if (e.type === "cost") list[i] = { ...t, costEur: (e as unknown as { costEur: number }).costEur, tokens: e.tokens ?? t.tokens };
          else if (!t.events.some((x) => x.id === e.id)) list[i] = { ...t, events: [...t.events, e] };
          return list;
        });
        if (e.type === "cost") { onTurn(); loadMeta(); }
      });
    }).catch((e) => setError((e as Error).message));
    return () => es?.close();
  }, [sid, onTurn]);

  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns]);

  const running = turns?.some((t) => ACTIVE.includes(t.status)) ?? false;
  async function send() {
    const msg = text.trim();
    if (!msg) return;
    const r = await act(() => api<Turn>(`/v1/sessions/${sid}/messages`, { method: "POST", body: { text: msg } }));
    if (r) {
      setText("");
      setTurns((ts) => (ts?.some((t) => t.runId === r.runId) ? ts : [...(ts ?? []), { ...r, events: [] }]));
    }
  }

  async function chooseModel(v: string) {
    let model: string | null = v === "__agent" ? null : v;
    if (v === "__autre") {
      model = window.prompt(tr("Modèle (fournisseur/modèle), ex. ollama/qwen2.5:3b ou anthropic/claude-sonnet-5-5"))?.trim() || "";
      if (!model) return;
    }
    setModelErr(null);
    try {
      await api(`/v1/sessions/${sid}/model`, { method: "PUT", body: { model } });
      await loadMeta();
    } catch (e) { setModelErr((e as Error).message); }
  }

  if (error) return <ErrorBox error={error} />;
  if (!turns) return <Loading />;
  return (
    <div className="card chat">
      <div className="row chat-head">
        {meta && (
          <label className="small chat-model">
            {tr("Modèle")}
            <select value={meta.modelOverride ? meta.model ?? "" : "__agent"} disabled={running} onChange={(e) => chooseModel(e.target.value)}
              title={tr("Effectif au prochain message ; l'historique est traduit pour le nouveau modèle.")}>
              <option value="__agent">{tr("celui de l'agent ({model})", { model: meta.agentModel })}</option>
              {meta.modelChoices.filter((m) => m !== meta.agentModel).map((m) => <option key={m} value={m}>{m}</option>)}
              <option value="__autre">{tr("autre…")}</option>
            </select>
          </label>
        )}
        {meta && meta.costByModel.length > 0 && (
          <span className="small muted" title={tr("Coût de la conversation par modèle")}>
            {meta.costByModel.map((m) => `${m.model.split("/")[1]} ${eur(m.costEur)} (${tr("{n} appel(s)", { n: m.calls })})`).join(" · ")}
          </span>
        )}
        <span style={{ flex: 1 }} />
        {turns.length > 0 && <><span className="small muted">{tr("{n} tour(s)", { n: turns.length })}</span>
          <Link className="btn small" to={`/rejouer/session/${sid}`}>▶ {tr("Rejouer")}</Link></>}
      </div>
      {modelErr && <ErrorBox error={modelErr} />}
      <div className="chat-log" aria-live="polite">
        {turns.length === 0 && <div className="muted small">{tr("Pose une question ou donne une consigne à l'agent.")}</div>}
        {turns.map((t) => <TurnView key={t.runId} t={t} />)}
        <div ref={end} />
      </div>
      <div className="chat-input">
        <textarea rows={2} value={text} placeholder={paused ? tr("Agent en pause : reprends-le pour discuter.") : tr("Message à l'agent (Ctrl+Entrée pour envoyer)")}
          disabled={paused} onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } }} />
        <button className="primary" disabled={paused || sending || running || !text.trim()} onClick={send}>{running ? tr("L'agent répond…") : tr("Envoyer")}</button>
      </div>
    </div>
  );
}

function TurnView({ t }: { t: Turn }) {
  const active = ACTIVE.includes(t.status);
  const said = t.events.filter((e) => e.type === "message");
  const lastSaid = said[said.length - 1]?.text;
  return (
    <div className="turn">
      {t.input && <div className="bubble user"><div className="msg">{t.input}</div></div>}
      {t.events.map((e, i) => <EventView key={e.id ?? i} e={e} />)}
      {!active && t.status === "succeeded" && t.output && t.output !== lastSaid && <div className="bubble agent"><Markdown text={t.output} /></div>}
      {t.status === "failed" && <div className="chat-notice bad">{tr("Tour en échec : {error}", { error: t.error })}</div>}
      <div className="turn-meta small muted">
        {active ? <><span className="dot-live" /> {t.status === "queued" ? tr("en file…") : tr("l'agent travaille…")}</> : <>{tr("run #{id}", { id: t.runId })} · {tr("{n} tokens", { n: t.tokens.toLocaleString(locale) })} · {eur(t.costEur)}{t.models?.length ? <> · <span className="mono">{t.models.join(" + ")}</span></> : null}</>}
      </div>
    </div>
  );
}

function EventView({ e }: { e: Ev }) {
  if (e.type === "message") return <div className="bubble agent"><Markdown text={e.text ?? ""} /></div>;
  if (e.type === "tool_call") return (
    <details className="tool-line"><summary>🔧 <code>{e.tool}</code> {e.args ? <span className="muted">{JSON.stringify(e.args).slice(0, 90)}</span> : null}</summary>
      {e.args ? <pre>{JSON.stringify(e.args, null, 2)}</pre> : null}</details>
  );
  if (e.type === "tool_result") return (
    <details className={`tool-line ${e.error ? "bad" : ""}`} open={e.error}>
      <summary>{e.error ? `⛔ ${tr("refusé ou en échec")}` : `↳ ${tr("résultat")}`} <code>{e.tool}</code></summary>
      <pre>{e.text}</pre>
    </details>
  );
  if (e.type === "approval") return <ApprovalInline e={e} />;
  if (e.type === "notice") return <div className={`chat-notice ${e.level === "error" ? "bad" : ""}`}>{e.text}</div>;
  return null;
}

function ApprovalInline({ e }: { e: Ev }) {
  const pending = useData(() => api<{ items: Approval[] }>("/v1/approvals", { query: { status: "all", limit: 100 } }), [e.id]);
  const a = pending.data?.items.find((x) => x.id === e.approval);
  if (a && a.status === "pending") return <ApprovalCard a={a} onDone={pending.reload} />;
  return <div className="chat-notice warn">{e.text}</div>;
}
