// Carte interactive : agents → outils → serveurs MCP. Couleur ET motif de trait selon les droits
// (jamais la couleur seule), étiquette sur chaque lien, et un lien qui s'allume à chaque appel.
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { AccessMap } from "../api";
import { RiskBadge, Status } from "../ui";
import { t as tr } from "../i18n";

type Kind = "read" | "write" | "approval" | "refused";
const STYLE: Record<Kind, { color: string; dash?: string; label: string }> = {
  read: { color: "var(--series-1)", label: tr("lecture") },
  write: { color: "var(--series-2)", label: tr("écriture") },
  approval: { color: "var(--series-3)", dash: "6 4", label: tr("sur approbation") },
  refused: { color: "var(--muted)", dash: "2 5", label: tr("refusé") },
};
const COL = [0, 380, 760];
const ROW = 104;
const LIVE_MS = 1600;

type Link = AccessMap["links"][number] & { kinds?: Record<string, string> };

function classify(l: Link): { kind: Kind; label: string } {
  const kinds = l.kinds ?? {};
  const writes = l.allowed.filter((a) => kinds[a] && kinds[a] !== "read");
  const reads = l.allowed.length - writes.length;
  if (!l.allowed.length && !l.approval.length) return { kind: "refused", label: l.problem ?? tr("aucune action autorisée") };
  const parts = [reads && tr("{n} lecture", { n: reads }), writes.length && tr("{n} écriture", { n: writes.length }), l.approval.length && tr("{n} sur approbation", { n: l.approval.length }), Object.keys(l.denied).length && tr("{n} refusée(s)", { n: Object.keys(l.denied).length })].filter(Boolean);
  return { kind: writes.length ? "write" : l.approval.length ? "approval" : "read", label: parts.join(" · ") };
}

function AgentNode({ data }: NodeProps) {
  const d = data as { name: string; phase: string; risk?: string; network: string; live: boolean };
  return (
    <div className={`gnode agent ${d.live ? "live" : ""}`}>
      <div className="row" style={{ justifyContent: "space-between", gap: 8 }}><b>{d.name}</b><RiskBadge grade={d.risk} /></div>
      <div className="row small" style={{ gap: 6 }}><Status value={d.phase} /><code>{d.network}</code></div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
function ToolNode({ data }: NodeProps) {
  const d = data as { name: string; managed: boolean; secret?: string | null; live: boolean };
  return (
    <div className={`gnode tool ${d.live ? "live" : ""}`}>
      <Handle type="target" position={Position.Left} />
      <b>{d.name}</b>
      <div className="small muted">{d.managed ? tr("géré par Garnison") : tr("externe")}{d.secret ? ` · 🔑 ${d.secret}` : ""}</div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
function ServerNode({ data }: NodeProps) {
  const d = data as { name: string; managed: boolean };
  return (
    <div className="gnode server">
      <Handle type="target" position={Position.Left} />
      <span className="mono small">{d.name}</span>
      <div className="small muted">{d.managed ? tr("réseau des outils") : tr("serveur MCP externe")}</div>
    </div>
  );
}
const nodeTypes = { agent: AgentNode, tool: ToolNode, server: ServerNode };

export default function AccessGraph({ map }: { map: AccessMap }) {
  const nav = useNavigate();
  const [live, setLive] = useState<Record<string, number>>({}); // id du lien → instant de l'appel
  const [tick, setTick] = useState(0); // redessin seulement au début et à la fin d'un appel

  useEffect(() => {
    const es = new EventSource("/v1/events?runs=true", { withCredentials: true });
    es.addEventListener("run", (m) => {
      const e = JSON.parse((m as MessageEvent).data) as { agent: string; type: string; tool?: string; ts?: string };
      if (e.type !== "tool.call" || !e.tool) return;
      const ref = e.tool.split("_")[0];
      const id = `${e.agent}->${ref}`;
      setLive((l) => ({ ...l, [id]: Date.now() }));
      setTimeout(() => setTick((x) => x + 1), LIVE_MS + 50); // fin de l'allumage
      (window as unknown as { __garnisonLive?: unknown }).__garnisonLive = { id, eventTs: e.ts, shownAt: new Date().toISOString() };
    });
    return () => es.close();
  }, []);

  const now = Date.now();
  const isLive = (id: string) => (live[id] ?? 0) > now - LIVE_MS;

  const { nodes, edges } = useMemo(() => {
    const servers = [...new Set(map.tools.map((t) => (t as { server?: string }).server ?? t.name))];
    const h = Math.max(map.agents.length, map.tools.length, servers.length);
    const y = (i: number, n: number) => (h - n) * ROW / 2 + i * ROW;
    const ns: Node[] = [
      ...map.agents.map((a, i) => ({ id: `a:${a.name}`, type: "agent", position: { x: COL[0], y: y(i, map.agents.length) },
        data: { ...a, live: map.links.some((l) => l.agent === a.name && isLive(`${a.name}->${l.tool}`)) } })),
      ...map.tools.map((t, i) => ({ id: `t:${t.name}`, type: "tool", position: { x: COL[1], y: y(i, map.tools.length) },
        data: { ...t, live: map.links.some((l) => l.tool === t.name && isLive(`${l.agent}->${t.name}`)) } })),
      ...servers.map((s, i) => ({ id: `s:${s}`, type: "server", position: { x: COL[2], y: y(i, servers.length) },
        data: { name: s, managed: s.startsWith("garnison-tool-") } })),
    ];
    const es: Edge[] = [
      ...map.links.map((l) => {
        const c = classify(l as Link), st = STYLE[c.kind], id = `${l.agent}->${l.tool}`, on = isLive(id);
        return {
          id, source: `a:${l.agent}`, target: `t:${l.tool}`, label: on ? `⚡ ${c.label}` : c.label, animated: on,
          className: on ? "live" : undefined,
          style: { stroke: st.color, strokeWidth: on ? 4 : 2, strokeDasharray: on ? undefined : st.dash },
          labelStyle: { fill: "var(--ink)", fontSize: 11 }, labelBgStyle: { fill: "var(--panel)" },
          markerEnd: { type: MarkerType.ArrowClosed, color: st.color },
          data: { kind: c.kind },
        } satisfies Edge;
      }),
      ...map.tools.map((t) => ({
        id: `${t.name}=>srv`, source: `t:${t.name}`, target: `s:${(t as { server?: string }).server ?? t.name}`,
        style: { stroke: "var(--line)", strokeWidth: 1.5 },
      })),
    ];
    return { nodes: ns, edges: es };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, live, tick]);

  return (
    <div className="card graph-card">
      <div className="graph-legend small">
        {(Object.keys(STYLE) as Kind[]).map((k) => (
          <span key={k}><svg width="34" height="8" aria-hidden="true"><line x1="0" y1="4" x2="34" y2="4" stroke={STYLE[k].color} strokeWidth="2.5" strokeDasharray={STYLE[k].dash} /></svg>{STYLE[k].label}</span>
        ))}
        <span>⚡ {tr("appel en cours")}</span>
      </div>
      <div className="graph" aria-label={tr("Graphe des accès agents, outils, serveurs MCP")}>
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }} minZoom={0.3}
          nodesDraggable={false} nodesConnectable={false} proOptions={{ hideAttribution: true }}
          onNodeClick={(_, n) => { const [k, name] = [n.id.slice(0, 1), n.id.slice(2)]; if (k === "a") nav(`/agents/${name}`); if (k === "t") nav(`/outils/${name}`); }}>
          <Background gap={24} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </div>
  );
}
