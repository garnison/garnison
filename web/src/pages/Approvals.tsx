import { Fragment, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Approval } from "../api";
import { useLive } from "../live";
import { ago, ErrorBox, Loading, Status, useAction, useData, when } from "../ui";
import { t } from "../i18n";

export function ApprovalCard({ a, onDone }: { a: Approval; onDone: () => void }) {
  const [run, busy] = useAction();
  const [note, setNote] = useState("");
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <div>
          <b>#{a.id}</b> · <Link to={`/agents/${a.agent}`}>{a.agent}</Link> {t("veut appeler")} <code>{a.tool}.{a.action}</code>
          <div className="small muted">{t("run")} <Link to={`/runs/${a.runId}`}>#{a.runId}</Link> · {t("demandé {d}", { d: ago(a.requestedAt) })} · {t("expire {d}", { d: ago(a.expiresAt) })} ({when(a.expiresAt)}), {t("refus par défaut")}</div>
        </div>
        <Status value={a.status} />
      </div>
      <div className="small muted" style={{ margin: "10px 0 4px" }}>{t("Arguments exacts qui seront envoyés :")}</div>
      <div className="kv">
        {Object.entries(a.arguments).map(([k, v]) => (
          <Fragment key={k}>
            <div className="mono">{k}</div>
            <pre>{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre>
          </Fragment>
        ))}
      </div>
      <details style={{ marginTop: 6 }}><summary className="small muted">{t("JSON brut")}</summary><pre>{JSON.stringify(a.arguments, null, 2)}</pre></details>
      <div className="row" style={{ marginTop: 10 }}>
        <input style={{ flex: 1, minWidth: 200 }} placeholder={t("Commentaire ou motif du refus (transmis à l'agent si refus)")}
               value={note} onChange={(e) => setNote(e.target.value)} />
        <button className="primary" disabled={busy}
          onClick={async () => { await run(() => api<Approval>(`/v1/approvals/${a.id}/approve`, { method: "POST", body: { comment: note || null } }), (r) => t("Demande #{id} : {status} — {result}", { id: r.id, status: r.status === "executed" ? t("exécutée") : r.status, result: r.result ?? "" })); onDone(); }}>
          {t("Approuver et envoyer")}
        </button>
        <button className="danger" disabled={busy}
          onClick={async () => { await run(() => api(`/v1/approvals/${a.id}/deny`, { method: "POST", body: { reason: note || null } }), t("Demande #{id} refusée", { id: a.id })); onDone(); }}>
          {t("Refuser")}
        </button>
      </div>
    </div>
  );
}

export default function ApprovalsPage() {
  const live = useLive();
  const pending = useData(() => api<{ items: Approval[] }>("/v1/approvals"), [live.version], 20000);
  const history = useData(() => api<{ items: Approval[] }>("/v1/approvals", { query: { status: "all", limit: 50 } }), [live.version]);
  const done = (history.data?.items ?? []).filter((a) => a.status !== "pending");
  return (
    <>
      <div className="head"><h1>{t("Approbations")}</h1><span className="muted small">{t("Actions de")} <code>approval.required_for</code>{t(" : rien ne part sans décision.")}</span></div>
      <ErrorBox error={pending.error} />
      {!pending.data ? <Loading /> : pending.data.items.length === 0 ? (
        <div className="card empty">{t("Aucune demande en attente.")}</div>
      ) : pending.data.items.map((a) => <ApprovalCard key={a.id} a={a} onDone={() => { pending.reload(); history.reload(); }} />)}
      <h2 style={{ marginTop: 26 }}>{t("Historique")}</h2>
      <div className="card" style={{ padding: 0 }}>
        {done.length === 0 ? <div className="empty">{t("Aucune décision encore.")}</div> : (
          <table>
            <thead><tr><th>{t("Demande")}</th><th>{t("Agent")}</th><th>{t("Action")}</th><th>{t("Décision")}</th><th>{t("Par")}</th><th>{t("Quand")}</th><th>{t("Résultat")}</th></tr></thead>
            <tbody>
              {done.map((a) => (
                <tr key={a.id}>
                  <td>#{a.id} <span className="small muted">{t("run")} <Link to={`/runs/${a.runId}`}>#{a.runId}</Link></span></td>
                  <td>{a.agent}</td><td><code>{a.tool}.{a.action}</code></td>
                  <td><Status value={a.status} /></td><td className="small">{a.decidedBy ?? "–"}</td>
                  <td className="small">{when(a.decidedAt)}</td>
                  <td className="small" style={{ maxWidth: 340 }}>{a.comment && <div className="muted">« {a.comment} »</div>}{a.result}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
