import { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError, type ApiClient, type ApplyResult, type Issue, type ResourceItem, type SecretItem } from "../api";
import { useLive } from "../live";
import { ago, ErrorBox, Loading, useAction, useData, when } from "../ui";
import { t as tr } from "../i18n";

type Tab = "apply" | "tools" | "secrets" | "keys" | "policies";

export default function ResourcesPage() {
  const [params, setParams] = useSearchParams();
  const tab = (params.get("t") as Tab) || "tools";
  const setTab = (t: Tab) => setParams({ t });
  return (
    <>
      <div className="head"><h1>{tr("Ressources")}</h1></div>
      <div className="tabs" role="tablist">
        {([["tools", tr("Outils")], ["secrets", tr("Secrets")], ["policies", tr("Policies")], ["keys", tr("Clés API")], ["apply", tr("Appliquer un YAML")]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
        ))}
      </div>
      {tab === "apply" && <Apply />}
      {tab === "tools" && <Simple plural="tools" kind="Tool" link={(n) => `/outils/${n}`} add={tr("Ajouter un outil")} />}
      {tab === "secrets" && <Secrets />}
      {tab === "keys" && <Keys />}
      {tab === "policies" && <Simple plural="policies" kind="Policy" link={(n) => `/modifier/policies/${n}`} add={tr("Nouvelle policy")} />}
    </>
  );
}

function IssueList({ issues }: { issues: Issue[] }) {
  return (
    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
      {issues.map((i, n) => (
        <li key={n} className={i.severity === "error" ? "c-bad" : "c-warn"}>
          {i.line != null && <span className="mono">{tr("ligne {n}", { n: i.line })} </span>}<code>{i.path}</code> : {i.message}
          {i.hint && <div className="muted small">→ {i.hint}</div>}
        </li>
      ))}
    </ul>
  );
}

function Apply() {
  const [text, setText] = useState("");
  const [result, setResult] = useState<ApplyResult | null>(null);
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [checked, setChecked] = useState<string | null>(null);
  const [run, busy] = useAction();
  const file = useRef<HTMLInputElement>(null);

  async function send(dry: boolean) {
    setIssues(null);
    setResult(null);
    try {
      const r = await api<ApplyResult>("/v1/apply", { method: "POST", yaml: text, query: dry ? { dryRun: "true" } : {} });
      setResult(r);
      setChecked(dry ? text : null);
    } catch (e) {
      const body = (e as ApiError).body as { issues?: Issue[] } | undefined;
      if (body?.issues) setIssues(body.issues);
      else await run(() => Promise.reject(e));
    }
  }
  return (
    <div className="card">
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
        <span className="small muted">{tr("Un ou plusieurs manifestes (séparés par")} <code>---</code>{tr("). Valider d'abord : rien n'est modifié.")}</span>
        <div className="row">
          <input ref={file} type="file" accept=".yaml,.yml" hidden onChange={async (e) => { const f = e.target.files?.[0]; if (f) setText(await f.text()); }} />
          <button onClick={() => file.current?.click()}>{tr("Ouvrir un fichier…")}</button>
        </div>
      </div>
      <textarea rows={18} spellCheck={false} value={text} onChange={(e) => { setText(e.target.value); setChecked(null); }}
                placeholder={"apiVersion: garnison.dev/v1\nkind: Agent\nmetadata:\n  name: …"} />
      <div className="row" style={{ marginTop: 10 }}>
        <button disabled={!text.trim() || busy} onClick={() => send(true)}>{tr("Valider")}</button>
        <button className="primary" disabled={!text.trim() || busy || checked !== text} title={checked !== text ? tr("Valide d'abord") : ""}
                onClick={() => send(false)}>{tr("Appliquer")}</button>
      </div>
      {issues && <div className="banner bad" style={{ marginTop: 12 }}><b>{tr("{n} erreur(s) : rien n'a été appliqué.", { n: issues.filter((i) => i.severity === "error").length })}</b><IssueList issues={issues} /></div>}
      {result && (
        <div className={`banner ${result.dryRun ? "warn" : "ok"}`} style={{ marginTop: 12 }}>
          <b>{result.dryRun ? tr("Validation réussie — ce qui serait fait :") : tr("Appliqué :")}</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {result.results.map((r) => <li key={r.kind + r.name}><code>{r.kind.toLowerCase()}/{r.name}</code> {r.action}{r.action !== "unchanged" && ` (${tr("génération {n}", { n: r.generation })})`}</li>)}
          </ul>
          {result.warnings.length > 0 && <IssueList issues={result.warnings} />}
        </div>
      )}
    </div>
  );
}

function DeleteButton({ plural, name, onDone }: { plural: string; name: string; onDone: () => void }) {
  const [run, busy] = useAction();
  return (
    <button className="danger small" disabled={busy} onClick={async () => {
      const typed = window.prompt(tr("Supprimer {what} ? C'est irréversible. Tape son nom pour confirmer :", { what: `${plural}/${name}` }));
      if (typed !== name) return;
      await run(() => api(`/v1/${plural}/${name}`, { method: "DELETE" }), tr("{name} supprimé", { name }));
      onDone();
    }}>{tr("Supprimer")}</button>
  );
}

function Simple({ plural, kind, link, add }: { plural: string; kind: string; link: (name: string) => string; add: string }) {
  const live = useLive();
  const nav = useNavigate();
  const d = useData(() => api<{ items: ResourceItem[] }>(`/v1/${plural}`), [plural, live.version]);
  if (d.error) return <ErrorBox error={d.error} />;
  if (!d.data) return <Loading />;
  const bar = <div className="row" style={{ justifyContent: "flex-end", marginBottom: 10 }}><Link className="btn primary" to={`/nouveau/${plural}`}>{add}</Link></div>;
  if (!d.data.items.length) return <>{bar}<div className="card empty">{tr("Aucun(e) {kind}.", { kind })}</div></>;
  return (
    <>{bar}
    <div className="card" style={{ padding: 0 }}>
      <table>
        <thead><tr><th>{tr("Nom")}</th><th>{tr("Détail")}</th><th>{tr("Labels")}</th><th>{tr("Gén.")}</th><th>{tr("Modifié")}</th><th /></tr></thead>
        <tbody>
          {d.data.items.map((r) => (
            <tr key={r.name} className="click" onClick={() => nav(link(r.name))}>
              <td><b>{r.name}</b></td>
              <td className="small mono">{String(r.endpoint ?? (r.selector ? JSON.stringify(r.selector) : r.transport ?? ""))}</td>
              <td className="small">{Object.entries(r.labels).map(([k, v]) => <span key={k} className="chip">{k}={v}</span>)}</td>
              <td>{r.generation}</td><td className="small">{ago(r.updatedAt)}</td>
              <td onClick={(e) => e.stopPropagation()}><DeleteButton plural={plural} name={r.name} onDone={d.reload} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

function Secrets() {
  const live = useLive();
  const d = useData(() => api<{ items: SecretItem[] }>("/v1/secrets"), [live.version]);
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [mode, setMode] = useState<"create" | "rotate">("create");
  const [run, busy] = useAction();
  async function save(e: React.FormEvent) {
    e.preventDefault();
    const r = await run(() => api<{ version: number }>(`/v1/secrets/${name}/value`, { method: "POST", body: { value, mode } }),
      (r) => tr("Secret {name} enregistré (version {v}). La valeur ne sera plus affichée.", { name, v: r.version }));
    setValue("");
    if (r) { setName(""); d.reload(); }
  }
  return (
    <>
      <div className="row" style={{ justifyContent: "flex-end", marginBottom: 10 }}><Link className="btn primary" to="/nouveau/secrets">{tr("Nouveau secret")}</Link></div>
      <div className="card" style={{ padding: 0 }}>
        {!d.data ? <Loading /> : (
          <table>
            <thead><tr><th>{tr("Nom")}</th><th>{tr("Source")}</th><th>{tr("Valeur")}</th><th>{tr("Dernière rotation")}</th><th /></tr></thead>
            <tbody>
              {d.data.items.map((s) => (
                <tr key={s.name}>
                  <td><b>{s.name}</b></td><td><code>{s.source}</code></td>
                  <td className="small">{s.value ? `v${s.value.version} · ${tr("créée {d}", { d: ago(s.value.createdAt) })}` : s.source === "store" ? <span className="c-warn">{tr("aucune valeur")}</span> : "–"}</td>
                  <td className="small">{s.value?.rotatedAt ? when(s.value.rotatedAt) : "–"}</td>
                  <td className="row">
                    {s.source === "store" && <button className="small" onClick={() => { setName(s.name); setMode(s.value ? "rotate" : "create"); }}>{s.value ? tr("Renouveler") : tr("Définir")}</button>}
                    <Link className="btn small" to={`/modifier/secrets/${s.name}`}>{tr("Modifier")}</Link>
                    <DeleteButton plural="secrets" name={s.name} onDone={d.reload} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <form className="card" onSubmit={save}>
        <h2>{mode === "rotate" ? tr("Renouveler {name}", { name }) : tr("Nouveau secret")}</h2>
        <div className="row">
          <label className="field">{tr("Nom")}<input value={name} onChange={(e) => setName(e.target.value)} placeholder="anthropic-key" readOnly={mode === "rotate"} /></label>
          <label className="field" style={{ flex: 1 }}>{tr("Valeur (chiffrée à l'enregistrement, jamais réaffichée)")}
            <input type="password" autoComplete="new-password" value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
          <button className="primary" style={{ marginTop: 16 }} disabled={!name || !value || busy}>{mode === "rotate" ? tr("Renouveler") : tr("Créer")}</button>
          {mode === "rotate" && <button type="button" className="ghost" style={{ marginTop: 16 }} onClick={() => { setMode("create"); setName(""); }}>{tr("Annuler")}</button>}
        </div>
        <div className="small muted" style={{ marginTop: 6 }}>{tr("Les passerelles utilisent la nouvelle valeur aussitôt, sans redémarrage. Le secret est créé avec")} <code>store: true</code> {tr("s'il n'existe pas.")}</div>
      </form>
    </>
  );
}

function Keys() {
  const live = useLive();
  const d = useData(() => api<{ items: ApiClient[] }>("/v1/api-clients"), [live.version]);
  const [form, setForm] = useState({ name: "", agents: "", allow: "", rate: "10/m", quota: "200/d" });
  const [shown, setShown] = useState<{ name: string; key: string; webhookSecret: string } | null>(null);
  const [run, busy] = useAction();
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  async function create(rotate = false, name = form.name) {
    const body = rotate ? { name, rotate: true } : {
      name, rate: form.rate, quota: form.quota,
      agents: form.agents.split(",").map((x) => x.trim()).filter(Boolean),
      webhookAllow: form.allow.split(/[\s,]+/).filter(Boolean),
    };
    const r = await run(() => api<ApiClient & { key: string; webhookSecret: string }>("/v1/api-clients", { method: "POST", body }));
    if (r) { setShown({ name: r.name, key: r.key, webhookSecret: r.webhookSecret }); d.reload(); }
  }
  return (
    <>
      {shown && (
        <div className="banner warn">
          <b>{tr("Clé de {name} : affichée une seule fois, copie-la maintenant.", { name: shown.name })}</b>
          <div className="row" style={{ marginTop: 8 }}><code style={{ wordBreak: "break-all" }}>{shown.key}</code><button className="small" onClick={() => navigator.clipboard.writeText(shown.key)}>{tr("Copier")}</button></div>
          <div className="small muted" style={{ marginTop: 8 }}>{tr("Secret de signature des webhooks (X-Garnison-Signature) :")}</div>
          <div className="row"><code style={{ wordBreak: "break-all" }}>{shown.webhookSecret}</code><button className="small" onClick={() => navigator.clipboard.writeText(shown.webhookSecret)}>{tr("Copier")}</button></div>
          <button className="small" style={{ marginTop: 8 }} onClick={() => setShown(null)}>{tr("C'est noté, masquer")}</button>
        </div>
      )}
      <div className="card" style={{ padding: 0 }}>
        {!d.data ? <Loading /> : d.data.items.length === 0 ? <div className="empty">{tr("Aucun client API.")}</div> : (
          <table>
            <thead><tr><th>{tr("Client")}</th><th>{tr("Agents")}</th><th className="num">{tr("Débit")}</th><th className="num">{tr("Aujourd'hui")}</th><th>{tr("Webhooks autorisés")}</th><th>{tr("Créé")}</th><th /></tr></thead>
            <tbody>
              {d.data.items.map((c) => (
                <tr key={c.name} style={c.revoked ? { opacity: 0.5 } : undefined}>
                  <td><b>{c.name}</b>{c.revoked && <span className="small c-bad"> {tr("révoqué")}</span>}</td>
                  <td className="small">{c.agents.join(", ")}</td>
                  <td className="num small">{c.ratePerMinute}/min</td>
                  <td className="num small">{c.usedToday} / {c.quotaPerDay}</td>
                  <td className="small mono">{c.webhookAllow.join(" ") || "–"}</td>
                  <td className="small">{ago(c.createdAt)}</td>
                  <td className="row">
                    <button className="small" disabled={busy} onClick={() => window.confirm(tr("Renouveler la clé de {name} ? L'ancienne cessera aussitôt.", { name: c.name })) && create(true, c.name)}>{tr("Renouveler")}</button>
                    {!c.revoked && <button className="danger small" disabled={busy} onClick={async () => { if (!window.confirm(tr("Révoquer {name} ?", { name: c.name }))) return; await run(() => api(`/v1/api-clients/${c.name}`, { method: "DELETE" }), tr("{name} révoqué", { name: c.name })); d.reload(); }}>{tr("Révoquer")}</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="card">
        <h2>{tr("Nouveau client")}</h2>
        <div className="row">
          <label className="field">{tr("Nom")}<input value={form.name} onChange={set("name")} placeholder="n8n" /></label>
          <label className="field">{tr("Agents (virgules, vide = tous)")}<input value={form.agents} onChange={set("agents")} placeholder="sentinelle" /></label>
          <label className="field" style={{ flex: 1 }}>{tr("Préfixes de webhook autorisés")}<input value={form.allow} onChange={set("allow")} placeholder="http://n8n.local:5678/" /></label>
          <label className="field">{tr("Débit")}<input size={6} value={form.rate} onChange={set("rate")} /></label>
          <label className="field">{tr("Quota")}<input size={6} value={form.quota} onChange={set("quota")} /></label>
          <button className="primary" style={{ marginTop: 16 }} disabled={!form.name || busy} onClick={() => create()}>{tr("Créer la clé")}</button>
        </div>
        <div className="small muted" style={{ marginTop: 6 }}>{tr("Appel :")} <code>POST /v1/agents/&lt;name&gt;/invoke</code> {tr("ou")} <code>/v1/chat/completions</code> (model <code>agent/&lt;name&gt;</code>). <Link to="/agents">{tr("Voir les agents")}</Link>.</div>
      </div>
    </>
  );
}
