import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type AgentSummary, type AuditEvent } from "../api";
import { useLive } from "../live";
import { ErrorBox, eur, Loading, useAction, useData, when } from "../ui";
import { t } from "../i18n";

function describe(e: AuditEvent): string {
  if (e.kind === "tool.call") return `${e.target}.${e.action}`;
  if (e.kind === "model.call") return e.target ?? "";
  if (e.target && e.action) return `${e.target} ${e.action}`;
  return e.target ?? e.action ?? "";
}

export function AuditTable({ rows }: { rows: AuditEvent[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!rows.length) return <div className="empty">{t("Aucun événement sur la période.")}</div>;
  return (
    <table>
      <thead><tr><th>{t("Quand")}</th><th>{t("Acteur")}</th><th>{t("Type")}</th><th>{t("Cible")}</th><th>{t("Résultat")}</th><th className="num">{t("Coût")}</th><th className="num">{t("Durée")}</th><th>{t("Run")}</th></tr></thead>
      <tbody>
        {rows.map((e) => (
          <Fragment key={e.id}>
            <tr className="click" onClick={() => setOpen(open === e.id ? null : e.id)}>
              <td className="small mono">{when(e.ts)}</td>
              <td className="small">{e.actor}</td>
              <td className="small"><code>{e.kind}</code></td>
              <td className="small" style={{ maxWidth: 300, wordBreak: "break-word" }}>{describe(e)}</td>
              <td className={`small ${e.result === "denied" ? "c-bad" : e.result === "failed" ? "c-warn" : "c-ok"}`}>{e.result}</td>
              <td className="num small">{e.costEur ? eur(e.costEur) : ""}</td>
              <td className="num small">{e.durationMs != null ? `${e.durationMs} ms` : ""}</td>
              <td className="small">{e.runId && <Link to={`/runs/${e.runId}`} onClick={(ev) => ev.stopPropagation()}>#{e.runId}</Link>}</td>
            </tr>
            {open === e.id && (
              <tr><td colSpan={8}><pre>{JSON.stringify({ agent: e.agent, details: e.details, hash: e.hash }, null, 2)}</pre></td></tr>
            )}
          </Fragment>
        ))}
      </tbody>
    </table>
  );
}

const KINDS = ["", "run", "model", "tool", "approval", "agent", "resource", "secret", "container", "webhook", "apikey", "emergency"];

export default function AuditPage() {
  const live = useLive();
  const [agent, setAgent] = useState("");
  const [kind, setKind] = useState("");
  const [since, setSince] = useState("24h");
  const [follow, setFollow] = useState(true);
  const [run, busy] = useAction();
  const agents = useData(() => api<{ items: AgentSummary[] }>("/v1/agents"), []);
  const query = { agent: agent || undefined, kind: kind || undefined, since, limit: 2000 };
  const data = useData(() => api<{ items: AuditEvent[] }>("/v1/audit", { query }), [agent, kind, since, follow ? live.version : 0]);
  const rows = useMemo(() => [...(data.data?.items ?? [])].sort((a, b) => b.ts.localeCompare(a.ts) || b.id - a.id), [data.data]);
  const totals = useMemo(() => ({
    cost: rows.filter((r) => r.kind === "model.call").reduce((s, r) => s + (r.costEur ?? 0), 0),
    models: rows.filter((r) => r.kind === "model.call").length,
    tools: rows.filter((r) => r.kind === "tool.call").length,
    denied: rows.filter((r) => r.result === "denied").length,
  }), [rows]);
  const exportUrl = (fmt: string) => `/v1/audit?${new URLSearchParams({ ...(agent && { agent }), ...(kind && { kind }), since, limit: "20000", format: fmt })}`;

  return (
    <>
      <div className="head">
        <h1>{t("Audit")}</h1>
        <div className="row">
          <button disabled={busy} onClick={() => run(() => api<{ ok: boolean; checked: number; brokenAt: number | null; reason?: string }>("/v1/audit/verify"),
            (r) => (r.ok ? t("Chaîne intacte : {n} événement(s) vérifié(s)", { n: r.checked }) : t("CHAÎNE ROMPUE à l'événement #{id} ({reason})", { id: r.brokenAt, reason: r.reason })))}>
            {t("Vérifier la chaîne")}
          </button>
          <a className="btn" href={exportUrl("csv")}>{t("Export CSV")}</a>
          <a className="btn" href={exportUrl("json")} target="_blank" rel="noreferrer">JSON</a>
        </div>
      </div>
      <div className="card row" style={{ marginBottom: 16 }}>
        <label className="field">{t("Agent")}
          <select value={agent} onChange={(e) => setAgent(e.target.value)}>
            <option value="">{t("tous")}</option>
            {agents.data?.items.map((a) => <option key={a.name}>{a.name}</option>)}
          </select>
        </label>
        <label className="field">{t("Type")}
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => <option key={k} value={k}>{k || t("tous")}</option>)}
          </select>
        </label>
        <label className="field">{t("Période")}
          <select value={since} onChange={(e) => setSince(e.target.value)}>
            {["1h", "24h", "7d", "30d"].map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
        <label className="row small" style={{ marginTop: 16 }}><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> {t("en direct")}</label>
        <div style={{ flex: 1 }} />
        <div className="small muted" style={{ marginTop: 16 }}>
          {t("{n} événement(s)", { n: rows.length })} · {t("{n} appel(s) de modèle", { n: totals.models })} · {t("{n} appel(s) d'outils", { n: totals.tools })} · {t("{n} refus", { n: totals.denied })} · <b>{eur(totals.cost)}</b>
        </div>
      </div>
      <ErrorBox error={data.error} />
      <div className="card" style={{ padding: 0 }}>{data.data ? <AuditTable rows={rows} /> : <Loading />}</div>
    </>
  );
}
