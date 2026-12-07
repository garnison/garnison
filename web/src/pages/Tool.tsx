import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type AccessMap, type ResourceItem } from "../api";
import { useLive } from "../live";
import { ago, ErrorBox, Loading, Status, useAction, useData } from "../ui";
import { t as tr } from "../i18n";

type Catalog = {
  tool: string;
  actions: { name: string; description: string }[] | null;
  error: string | null;
  access: { agent: string; actions: string[]; denied: Record<string, string>; allowed: boolean; reason: string | null }[];
};

export default function ToolPage() {
  const { name = "" } = useParams();
  const nav = useNavigate();
  const live = useLive();
  const [run, busy] = useAction();
  const tool = useData(() => api<ResourceItem & { manifest: { spec: Record<string, any>; metadata: Record<string, any> } }>(`/v1/tools/${name}`), [name, live.version]);
  const cat = useData(() => api<Catalog>(`/v1/tools/${name}/catalog`), [name]);
  const map = useData(() => api<AccessMap>("/v1/access-map"), [name, live.version]);
  if (tool.error) return <ErrorBox error={tool.error} />;
  if (!tool.data) return <Loading />;
  const t = tool.data;
  const spec = t.manifest.spec;
  const managed = !!(spec.image || spec.transport === "stdio");
  const phase = map.data?.tools.find((x) => x.name === name)?.phase;
  const links = (map.data?.links ?? []).filter((l) => l.tool === name);

  return (
    <>
      <div className="head">
        <div>
          <div className="small muted"><Link to="/ressources?t=tools">{tr("Outils")}</Link> /</div>
          <h1>{name} {managed && phase && <Status value={phase} />}</h1>
          <div className="small muted">{t.manifest.metadata.description}</div>
        </div>
        <div className="row">
          <Link className="btn primary" to={`/modifier/tools/${name}`}>{tr("Modifier")}</Link>
          <button className="danger" disabled={busy} onClick={async () => {
            if (window.prompt(tr("Supprimer l'outil {name} ? Les agents qui l'utilisent perdront son accès. Tape son nom :", { name })) !== name) return;
            if (await run(() => api(`/v1/tools/${name}`, { method: "DELETE" }), tr("Outil {name} supprimé", { name }))) nav("/ressources?t=tools");
          }}>{tr("Supprimer")}</button>
        </div>
      </div>
      <div className="grid2">
        <div className="card">
          <h2>{tr("Configuration")}</h2>
          <div className="kv">
            <div>{tr("Type")}</div><div>{spec.transport === "stdio" ? tr("commande stdio (pont MCP)") : spec.image ? tr("image gérée par Garnison") : tr("serveur externe")}</div>
            <div>{tr("Point d'accès")}</div><div className="mono">{String(t.endpoint ?? (spec.image ? `http://garnison-tool-${name}:${spec.port ?? 8000}${spec.path ?? "/mcp"}` : ""))}{managed && <div className="small muted" style={{ fontFamily: "inherit" }}>{tr("conteneur garnison-tool-{name}, joignable par la seule passerelle MCP", { name })}</div>}</div>
            {spec.secretRef && <><div>{tr("Secret")}</div><div><code>{spec.secretRef}</code> <span className="small muted">{tr("ajouté par la passerelle")}</span></div></>}
            {Object.keys(spec.env ?? {}).length > 0 && <><div>{tr("Environnement")}</div><div className="small mono">{Object.entries(spec.env).map(([k, v]) => `${k}=${v}`).join("  ")}</div></>}
            {(spec.mounts ?? []).length > 0 && <><div>{tr("Dossiers (lecture seule)")}</div><div className="small mono">{spec.mounts.map((x: { hostPath: string; path: string }) => `${x.hostPath} → ${x.path}`).join(", ")}</div></>}
            <div>{tr("Agents autorisés")}</div><div>{Object.keys(spec.allowedAgents?.selector ?? {}).length ? Object.entries(spec.allowedAgents.selector).map(([k, v]) => <span key={k} className="chip">{k}={String(v)}</span>) : <span className="c-warn">{tr("tous (aucun sélecteur)")}</span>}</div>
            <div>{tr("Génération")}</div><div>{t.generation} · {tr("modifié {d}", { d: ago(t.updatedAt) })}</div>
          </div>
        </div>
        <div className="card">
          <h2>{tr("Agents qui y ont accès")}</h2>
          {links.length === 0 ? <div className="muted">{tr("Aucun agent n'utilise cet outil. Accorde-le depuis la fiche d'un agent (Modifier → Outils et actions).")}</div> : (
            <table><tbody>
              {links.map((l) => (
                <tr key={l.agent}>
                  <td><Link to={`/agents/${l.agent}`}><b>{l.agent}</b></Link>{l.problem && <div className="small c-bad">{l.problem}</div>}</td>
                  <td>{l.allowed.map((x) => <span key={x} className="chip ok">{x}</span>)}{l.approval.map((x) => <span key={x} className="chip warn">{x}</span>)}{Object.entries(l.denied).map(([x, why]) => <span key={x} className="chip bad" title={why}>{x}</span>)}</td>
                </tr>
              ))}
            </tbody></table>
          )}
        </div>
      </div>
      <div className="card">
        <h2>{tr("Actions exposées par le serveur")}</h2>
        {!cat.data ? <Loading what={tr("Interrogation du serveur MCP")} /> : cat.data.actions === null ? (
          <div className="banner warn">{cat.data.error ?? tr("Serveur injoignable.")} {managed && tr("Un outil géré met quelques secondes à démarrer après sa création.")}</div>
        ) : (
          <table>
            <thead><tr><th>{tr("Action")}</th><th>{tr("Description")}</th><th>{tr("Utilisée par")}</th></tr></thead>
            <tbody>
              {cat.data.actions.map((a) => {
                const users = links.filter((l) => l.allowed.includes(a.name) || l.approval.includes(a.name)).map((l) => l.agent);
                return (
                  <tr key={a.name}>
                    <td><code>{a.name}</code></td>
                    <td className="small">{a.description}</td>
                    <td className="small">{users.join(", ") || <span className="muted">–</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
