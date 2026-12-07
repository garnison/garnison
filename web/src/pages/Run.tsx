import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type Approval, type Checkpoint, type Run, type RunEvent } from "../api";
import { useLive } from "../live";
import { ErrorBox, eur, Loading, Status, tokens, useAction, useData, when } from "../ui";
import { Markdown } from "../markdown";
import { ApprovalCard } from "./Approvals";
import { locale, t } from "../i18n";

export default function RunPage() {
  const { id = "" } = useParams();
  const live = useLive();
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const last = useRef<number | null>(null);
  const [act, busy] = useAction();

  // Fil des actions : interrogé toutes les 2 s tant que le run n'est pas terminé.
  useEffect(() => {
    let live = true;
    last.current = null;
    setEvents([]);
    async function tick() {
      try {
        const r = await api<{ run: Run; items: RunEvent[] }>(`/v1/runs/${id}/events`, { query: { after: last.current ?? undefined } });
        if (!live) return;
        setRun(r.run);
        if (r.items.length) {
          last.current = r.items[r.items.length - 1].id;
          setEvents((xs) => [...xs, ...r.items]);
        }
        if (["queued", "running"].includes(r.run.status)) timer = setTimeout(tick, 2000);
      } catch (e) {
        if (live) setError((e as Error).message);
      }
    }
    let timer = setTimeout(tick, 0);
    return () => { live = false; clearTimeout(timer); };
  }, [id]);

  const checkpoints = useData(() => api<{ items: Checkpoint[] }>(`/v1/runs/${id}/checkpoints`), [id, run?.status, events.length]);
  const approvals = useData(() => api<{ items: Approval[] }>("/v1/approvals", { query: { status: "pending" } }), [id, live.version]);
  const mine = (approvals.data?.items ?? []).filter((a) => String(a.runId) === id);

  if (error) return <ErrorBox error={error} />;
  if (!run) return <Loading />;
  const active = ["queued", "running"].includes(run.status);

  async function resumeFrom(seq: number) {
    if (!window.confirm(t("Relancer le run #{id} depuis le checkpoint #{seq} ?", { id: run!.id, seq }))) return;
    const r = await act(() => api(`/v1/agents/${run!.agent}/resume`, { method: "POST", query: { from: seq, run: run!.id } }), t("Run #{id} remis en file depuis le checkpoint #{seq}", { id: run!.id, seq }));
    if (r) window.location.reload();
  }

  return (
    <>
      <div className="head">
        <div>
          <div className="small muted"><Link to="/agents">{t("Agents")}</Link> / <Link to={`/agents/${run.agent}`}>{run.agent}</Link> /</div>
          <h1>{t("Run")} #{run.id} <Status value={run.status} /> {active && <span className="dot-live" title={t("Mise à jour en direct")} />}</h1>
        </div>
        <div className="row">
          {!active && <Link className="btn" to={run.sessionId ? `/rejouer/session/${run.sessionId}` : `/rejouer/run/${run.id}`}>▶ {t("Rejouer")}</Link>}
        </div>
        {run.status === "queued" && (
          <button className="danger" disabled={busy} onClick={() => act(() => api(`/v1/runs/${run.id}/cancel`, { method: "POST" }), t("Run annulé"))}>{t("Annuler")}</button>
        )}
      </div>
      {mine.map((a) => <ApprovalCard key={a.id} a={a} onDone={approvals.reload} />)}
      <div className="grid2">
        <div className="card">
          <h2>{t("Détails")}</h2>
          <div className="kv">
            <div>{t("Déclenchement")}</div><div>{{ manual: t("manuel"), schedule: t("planifié"), api: "API", chat: t("chat"), bench: t("banc d'essai") }[run.trigger]}{run.client && ` · ${t("client {name}", { name: run.client })}`}</div>
            <div>{t("Modèle")}</div><div className="mono">{run.model}</div>
            <div>{t("En file")}</div><div>{when(run.queuedAt)}</div>
            <div>{t("Démarré / fini")}</div><div>{when(run.startedAt)} → {when(run.finishedAt)}{run.durationSeconds != null && ` (${run.durationSeconds} s)`}</div>
            <div>{t("Consommation")}</div><div>{t("{n} tokens", { n: tokens(run.usage) })} · {t("{n} appel(s) d'outils", { n: run.usage.toolCalls })} · <b>{eur(run.costEur)}</b></div>
            {run.resumes > 0 && <><div>{t("Reprises")}</div><div>{run.resumes}{run.resumeFrom != null && ` (${t("depuis le checkpoint #{seq}", { seq: run.resumeFrom })})`}</div></>}
            {run.webhook && <><div>Webhook</div><div><Status value={run.webhook.status} /> {t("{n} tentative(s)", { n: run.webhook.attempts })}</div></>}
          </div>
          {run.input && <><div className="small muted" style={{ margin: "12px 0 4px" }}>{t("Demande")}</div><pre>{run.input}</pre></>}
          {run.error && <div className="banner bad" style={{ marginTop: 12 }}>{run.error}</div>}
        </div>
        <div className="card">
          <h2>{t("Checkpoints")}</h2>
          {!checkpoints.data?.items.length ? <div className="muted">{t("Aucun checkpoint.")}</div> : (
            <table>
              <thead><tr><th>{t("N°")}</th><th>{t("Quand")}</th><th>{t("Type")}</th><th className="num">{t("Étape")}</th><th className="num">{t("Outils")}</th><th className="num">{t("Taille")}</th><th /></tr></thead>
              <tbody>
                {checkpoints.data.items.map((c) => (
                  <tr key={c.seq}>
                    <td>#{c.seq}</td><td className="small">{new Date(c.createdAt).toLocaleTimeString(locale)}</td><td className="small">{c.kind}</td>
                    <td className="num">{c.step}</td><td className="num">{c.usage.toolCalls}</td>
                    <td className="num small">{t("{n} Ko", { n: (c.sizeBytes / 1024).toFixed(1) })}</td>
                    <td>{!active && <button className="small" disabled={busy} onClick={() => resumeFrom(c.seq)}>{t("Reprendre d'ici")}</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
      {run.output && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between" }}><h2>{t("Résultat")}</h2><button className="small" onClick={() => navigator.clipboard.writeText(run.output ?? "")}>{t("Copier")}</button></div>
          <Markdown text={run.output} />
        </div>
      )}
      <div className="card">
        <h2>{t("Fil des actions")}</h2>
        {events.length === 0 ? <div className="muted">{active ? t("En attente du worker…") : t("Aucun événement.")}</div> : (
          <div className="feed">
            {events.map((e) => (
              <div key={e.id} className={`ev ${e.level}`}>
                <span className="small muted mono">{new Date(e.ts).toLocaleTimeString(locale)}</span>
                <span className="msg">{e.message}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
