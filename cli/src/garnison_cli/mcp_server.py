"""Garnison comme serveur MCP : piloter Garnison depuis Claude ou tout client MCP.

    gsn mcp                                   lecture seule
    gsn mcp --allow pause,resume,approve      + ces actions en écriture

Lecture : vue d'ensemble, agents (avec leur note de risque), fiche d'un agent, runs, audit,
approbations en attente. Écriture : seules les actions autorisées par --allow sont exposées
(les autres n'existent pas pour le client). Chaque requête porte l'en-tête X-Garnison-Actor
(mcp:<nom>) : dans l'audit, ces actions apparaissent sous cet acteur, pas sous « admin ».
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .client import ApiError, GarnisonClient, Unreachable

WRITE_ACTIONS = ("pause", "resume", "run", "approve", "deny")


def _eur(v: float | None) -> str:
    if not v:
        return "0 €"
    return f"{v:.4f} €".replace(".", ",") if v < 0.01 else f"{v:.2f} €".replace(".", ",")


def build_server(c: GarnisonClient, allow: set[str] | None = None) -> MCPServer:
    allow = set(allow or ())
    unknown = allow - set(WRITE_ACTIONS)
    if unknown:
        raise ValueError(
            f"actions inconnues : {', '.join(sorted(unknown))} (possibles : {', '.join(WRITE_ACTIONS)})"
        )
    server = MCPServer(
        "garnison",
        instructions=(
            "Plan de contrôle Garnison : agents IA, coûts, droits, audit, approbations. "
            "Commence par `overview` pour l'état général. "
            + (
                f"Actions autorisées : {', '.join(sorted(allow))}. "
                if allow
                else "Accès en lecture seule. "
            )
            + "Chaque action est tracée dans l'audit de Garnison."
        ),
    )

    def api(method: str, path: str, **kw: Any) -> Any:
        try:
            return c._request(method, path, **kw)
        except ApiError as exc:
            raise ToolError(f"{exc}{f' ({exc.hint})' if exc.hint else ''}") from exc
        except Unreachable as exc:
            raise ToolError(str(exc)) from exc

    # -- lecture --------------------------------------------------------------------------

    @server.tool()
    def overview() -> str:
        """État général : agents, coût du jour, runs, appels, approbations, points d'attention."""
        o = api("GET", "/v1/overview")
        a, t = o["agents"], o["today"]
        lines = [
            f"Agents : {a['running']} en marche sur {a['total']} ({a['paused']} en pause, {a['failed']} en échec).",
            f"Coût du jour : {_eur(t['cost'])} (plafond cumulé {_eur(o['capTotalEur'])}).",
            f"Runs du jour : {t['runsOk']} réussis, {t['runsFailed']} en échec ; "
            f"{o['runs']['running']} en cours, {o['runs']['queued']} en file.",
            f"Appels : {t['modelCalls']} au modèle ({t['tokens']} tokens), {t['toolCalls']} aux outils "
            f"dont {t['denied']} refusés.",
            f"Approbations en attente : {o['pendingApprovals']}.",
        ]
        if o["attention"]:
            lines.append("À regarder :")
            lines += [
                f"- [{x['level']}] {x['agent'] or ''} {x['message']}".replace("  ", " ")
                for x in o["attention"]
            ]
        if o["upcoming"]:
            lines.append(
                "Prochains runs : "
                + ", ".join(f"{u['agent']} ({u['at'][:16]})" for u in o["upcoming"])
            )
        return "\n".join(lines)

    @server.tool()
    def list_agents() -> str:
        """Les agents : statut, note de risque (A à F), coût du jour sur plafond, planification."""
        items = api("GET", "/v1/agents")["items"]
        if not items:
            return "Aucun agent."
        return "\n".join(
            f"{x['name']} | {x['status']['phase']} | risque {(x.get('risk') or {}).get('grade', '?')} | "
            f"{_eur(x['budget']['spentTodayEur'])} / {_eur(x['budget']['maxCostPerDayEur'])} | "
            f"{x['schedule'] or 'manuel'} | {x['model']}"
            for x in items
        )

    @server.tool()
    def describe_agent(name: str) -> str:
        """Fiche d'un agent : droits effectifs par outil, note de risque détaillée, budget."""
        a = api("GET", f"/v1/agents/{name}")
        eff, risk = a["effective"], a.get("risk") or {}
        gated = set(((a["manifest"]["spec"].get("approval") or {}).get("required_for")) or [])
        lines = [
            f"{a['name']} — {a['status']['phase']} ({a['status'].get('reason') or ''})",
            f"Modèle : {eff['model']['name']} · réseau {eff['network']['mode']} · "
            f"planification {a['schedule'] or 'manuelle'}",
            f"Budget : {_eur(a['budget']['spentTodayEur'])} dépensés sur {_eur(a['budget']['maxCostPerDayEur'])} aujourd'hui",
            f"Risque : {risk.get('grade', '?')} ({risk.get('points', 0)} points)",
        ]
        lines += [f"  +{d['points']} {d['reason']}" for d in risk.get("details", [])]
        lines.append("Outils :")
        for t in eff["tools"]:
            acts = [f"{x}{' (approbation)' if x in gated else ''}" for x in t["allowed"]]
            denied = [f"{x} refusé ({why})" for x, why in t["denied"].items()]
            lines.append(
                f"  {t['tool']} : {', '.join(acts + denied) or 'aucune action'}"
                + (f" — {t['problem']}" if t["problem"] else "")
            )
        if eff["policies"]:
            lines.append("Policies : " + ", ".join(eff["policies"]))
        return "\n".join(lines)

    @server.tool()
    def list_runs(agent: str | None = None, limit: int = 10) -> str:
        """Derniers runs (tous les agents ou un seul) : statut, durée, tokens, coût."""
        items = api(
            "GET",
            "/v1/runs",
            params={
                k: v for k, v in {"agent": agent, "limit": max(1, min(limit, 50))}.items() if v
            },
        )["items"]
        if not items:
            return "Aucun run."
        return "\n".join(
            f"#{r['id']} {r['agent']} | {r['status']} | {r['trigger']} | {r['queuedAt'][:16]} | "
            f"{r['durationSeconds'] or '-'} s | {r['usage']['inputTokens'] + r['usage']['outputTokens']} tokens | "
            f"{_eur(r['costEur'])}"
            for r in items
        )

    @server.tool()
    def get_run(run_id: int) -> str:
        """Détail d'un run : statut, consommation, erreur éventuelle et résultat de l'agent."""
        r = api("GET", f"/v1/runs/{run_id}")
        out = (r.get("output") or "")[:6000]
        return (
            f"Run #{r['id']} de {r['agent']} : {r['status']} ({r['trigger']}), {r['durationSeconds'] or '-'} s, "
            f"{r['usage']['toolCalls']} appel(s) d'outils, {_eur(r['costEur'])}.\n"
            + (f"Erreur : {r['error']}\n" if r.get("error") else "")
            + (f"Résultat :\n{out}" if out else "Pas de résultat.")
        )

    @server.tool()
    def audit(
        agent: str | None = None, since: str = "24h", kind: str | None = None, limit: int = 30
    ) -> str:
        """Journal d'audit : qui a fait quoi, quand, pour combien (le plus récent d'abord)."""
        params = {
            k: v
            for k, v in {"agent": agent, "since": since, "kind": kind, "limit": 2000}.items()
            if v
        }
        items = sorted(
            api("GET", "/v1/audit", params=params)["items"], key=lambda e: e["ts"], reverse=True
        )
        items = items[: max(1, min(limit, 200))]
        if not items:
            return "Aucun événement."
        return "\n".join(
            f"{e['ts'][:19]} | {e['actor']} | {e['kind']} | {e.get('target') or ''} {e.get('action') or ''} | "
            f"{e['result']}{' | ' + _eur(e['costEur']) if e.get('costEur') else ''}"
            f"{' | run #' + str(e['runId']) if e.get('runId') else ''}"
            for e in items
        )

    @server.tool()
    def list_approvals() -> str:
        """Demandes d'approbation en attente, avec les arguments exacts de chaque action."""
        items = api("GET", "/v1/approvals")["items"]
        if not items:
            return "Aucune demande en attente."
        return "\n\n".join(
            f"#{a['id']} : {a['agent']} veut {a['tool']}.{a['action']} (run #{a['runId']}, expire {a['expiresAt'][:16]})\n"
            f"{json.dumps(a['arguments'], ensure_ascii=False, indent=2)}"
            for a in items
        )

    # -- écriture (seulement si autorisée) ------------------------------------------------

    if "pause" in allow:

        @server.tool()
        def pause_agent(name: str) -> str:
            """Met un agent en pause : son conteneur est arrêté, aucun run ne démarre."""
            api("POST", f"/v1/agents/{name}/pause")
            return f"Agent {name} mis en pause."

    if "resume" in allow:

        @server.tool()
        def resume_agent(name: str) -> str:
            """Relance un agent en pause."""
            r = api("POST", f"/v1/agents/{name}/resume")
            return f"Agent {name} relancé." + (
                f" Attention : {r['warning']}" if r.get("warning") else ""
            )

    if "run" in allow:

        @server.tool()
        def run_agent(name: str, input: str | None = None) -> str:
            """Lance un run de l'agent (avec une consigne facultative). Suivre avec get_run."""
            r = api("POST", f"/v1/agents/{name}/runs", json={"input": input} if input else None)
            return f"Run #{r['id']} lancé pour {name} (statut : {r['status']})."

    if "approve" in allow:

        @server.tool()
        def approve(approval_id: int, comment: str | None = None) -> str:
            """Approuve une demande : Garnison exécute l'action avec les arguments affichés."""
            r = api("POST", f"/v1/approvals/{approval_id}/approve", json={"comment": comment})
            return f"Demande #{approval_id} : {r['status']}. {r.get('result') or ''}".strip()

    if "deny" in allow:

        @server.tool()
        def deny(approval_id: int, reason: str | None = None) -> str:
            """Refuse une demande ; le motif est transmis à l'agent."""
            api("POST", f"/v1/approvals/{approval_id}/deny", json={"reason": reason})
            return f"Demande #{approval_id} refusée."

    return server
