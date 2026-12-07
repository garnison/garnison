import { lazy, Suspense, useState } from "react";
import { Link } from "react-router-dom";

// React Flow est lourd : chargé seulement à l'ouverture de la carte.
const AccessGraph = lazy(() => import("./AccessGraph"));
const AccessGraph3D = lazy(() => import("./AccessGraph3D"));
import { api, type AccessMap } from "../api";
import { useLive } from "../live";
import { ErrorBox, Loading, Status, useData } from "../ui";
import { t as tr } from "../i18n";

export default function AccessPage() {
  const live = useLive();
  const m = useData(() => api<AccessMap>("/v1/access-map"), [live.version]);
  const [view, setView] = useState<"graphe" | "3d" | "tableau">("graphe");
  if (m.error) return <ErrorBox error={m.error} />;
  if (!m.data) return <Loading />;
  const { agents, tools, links } = m.data;
  const cell = (agent: string, tool: string) => links.find((l) => l.agent === agent && l.tool === tool);
  return (
    <>
      <div className="head">
        <h1>{tr("Carte des accès")}</h1>
        <span className="small muted">{tr("Ce que chaque agent peut réellement appeler, après policies et sélecteurs. Tout le reste est refusé par la passerelle MCP.")}</span>
      </div>
      <div className="tabs only-desktop" role="tablist">
        <button role="tab" aria-selected={view === "graphe"} className={view === "graphe" ? "on" : ""} onClick={() => setView("graphe")}>{tr("Graphe")}</button>
        <button role="tab" aria-selected={view === "3d"} className={view === "3d" ? "on" : ""} onClick={() => setView("3d")}>3D</button>
        <button role="tab" aria-selected={view === "tableau"} className={view === "tableau" ? "on" : ""} onClick={() => setView("tableau")}>{tr("Tableau")}</button>
      </div>
      {agents.length > 0 && view === "graphe" && (
        <div className="only-desktop">
          <Suspense fallback={<Loading what={tr("Chargement de la carte")} />}><AccessGraph map={m.data} /></Suspense>
        </div>
      )}
      {agents.length > 0 && view === "3d" && (
        <div className="only-desktop">
          <Suspense fallback={<Loading what={tr("Chargement de la vue 3D")} />}><AccessGraph3D map={m.data} /></Suspense>
        </div>
      )}
      {agents.length === 0 ? <div className="card empty">{tr("Aucun agent.")}</div> : (
        <div className={`card ${view !== "tableau" ? "only-mobile" : ""}`} style={{ padding: 0, overflowX: "auto" }}>
          <table className="matrix">
            <thead>
              <tr>
                <th>{tr("Agent \\ Outil")}</th>
                {tools.map((t) => (
                  <th key={t.name}>{t.name}<div className="small muted" style={{ textTransform: "none", fontWeight: 400 }}>{t.managed ? tr("géré par Garnison") : tr("externe")}</div></th>
                ))}
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => (
                <tr key={a.name}>
                  <td><Link to={`/agents/${a.name}`}><b>{a.name}</b></Link><div className="row small"><Status value={a.phase} /><code>{a.network}</code></div></td>
                  {tools.map((t) => {
                    const l = cell(a.name, t.name);
                    if (!l) return <td key={t.name} className="cell muted small">—</td>;
                    return (
                      <td key={t.name} className="cell">
                        {l.problem && <div className="small c-bad">{l.problem}</div>}
                        {l.allowed.map((x) => <span key={x} className="chip ok">{x}</span>)}
                        {l.approval.map((x) => <span key={x} className="chip warn" title={tr("Soumise à approbation humaine")}>{x}</span>)}
                        {Object.entries(l.denied).map(([x, why]) => <span key={x} className="chip bad" title={why}>{x}</span>)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="small muted" style={{ marginTop: 10 }}>
        <span className="chip ok">{tr("autorisée")}</span><span className="chip warn">{tr("sur approbation")}</span><span className="chip bad">{tr("refusée par policy")}</span>
        · {tr("Un agent n'atteint jamais un serveur MCP en direct : réseau isolé, passerelle obligatoire.")}
      </div>
    </>
  );
}
