"""Policies : garde-fous appliqués aux agents d'après leurs labels.

Une Policy ne peut que restreindre. Plusieurs Policy peuvent viser le même agent : la plus
restrictive l'emporte. Points d'application :
- `tools.deny`  → passerelle MCP (l'action disparaît, même si le YAML de l'agent la demande) ;
- `models.allow` → passerelle modèles (modèle refusé) ;
- `network`     → réconciliateur (l'agent ne démarre pas) ;
- `limits.maxCostPerDay` → passerelle modèles (budget, voir budget.py).
"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ResourceRow


def selector_matches(selector: dict[str, str], labels: dict[str, str]) -> bool:
    return all(labels.get(k) == v for k, v in selector.items())


def matching(session: Session, agent: ResourceRow) -> list[ResourceRow]:
    labels = agent.labels or {}
    return [
        p
        for p in session.scalars(
            select(ResourceRow).where(ResourceRow.kind == "Policy").order_by(ResourceRow.name)
        )
        if selector_matches(p.manifest["spec"].get("selector") or {}, labels)
    ]


def denied_actions(policies: list[ResourceRow], tool: str) -> dict[str, str]:
    """Actions refusées sur un outil : {action ou "*": nom de la policy}."""
    out: dict[str, str] = {}
    for p in policies:
        for rule in (p.manifest["spec"].get("tools") or {}).get("deny") or []:
            if rule["ref"] == tool:
                for action in rule["actions"]:
                    out.setdefault(action, p.name)
    return out


def model_refusal(policies: list[ResourceRow], provider: str, name: str) -> str | None:
    target = f"{provider}/{name}"
    for p in policies:
        allow = (p.manifest["spec"].get("models") or {}).get("allow")
        if allow and not any(fnmatch.fnmatch(target, pattern) for pattern in allow):
            return (
                f"Modèle `{target}` interdit par la policy `{p.name}` "
                f"(autorisés : {', '.join(allow)})."
            )
    return None


def network_refusal(policies: list[ResourceRow], mode: str) -> str | None:
    for p in policies:
        allowed = p.manifest["spec"].get("network")
        if allowed and mode not in allowed:
            return (
                f"Mode réseau `{mode}` interdit par la policy `{p.name}` "
                f"(autorisés : {', '.join(allowed)})."
            )
    return None


@dataclass
class ToolAccess:
    tool: str
    requested: list[str]
    allowed: list[str]
    denied: dict[str, str]  # action : raison
    problem: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "requested": self.requested,
            "allowed": self.allowed,
            "denied": self.denied,
            "problem": self.problem,
        }


def tool_access(
    session: Session, agent: ResourceRow, tools: dict[str, ResourceRow] | None = None
) -> list[ToolAccess]:
    """Ce que l'agent peut réellement faire avec chaque outil qu'il demande."""
    if tools is None:
        tools = {
            t.name: t
            for t in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Tool"))
        }
    policies = matching(session, agent)
    labels = agent.labels or {}
    out = []
    for grant in agent.manifest["spec"].get("tools") or []:
        ref, requested = grant["ref"], sorted(set(grant["actions"]))
        tool = tools.get(ref)
        if tool is None:
            out.append(ToolAccess(ref, requested, [], {}, "outil introuvable"))
            continue
        selector = tool.manifest["spec"].get("allowedAgents", {}).get("selector") or {}
        if not selector_matches(selector, labels):
            out.append(
                ToolAccess(
                    ref, requested, [], {}, "labels de l'agent hors du sélecteur allowedAgents"
                )
            )
            continue
        deny = denied_actions(policies, ref)
        denied = {
            a: f"policy {deny.get(a) or deny['*']}" for a in requested if a in deny or "*" in deny
        }
        allowed = [a for a in requested if a not in denied]
        out.append(ToolAccess(ref, requested, allowed, denied))
    return out


def effective(session: Session, agent: ResourceRow) -> dict[str, Any]:
    from .budget import daily_cap

    policies = matching(session, agent)
    spec = agent.manifest["spec"]
    cap, source = daily_cap(session, agent)
    return {
        "policies": [p.name for p in policies],
        "model": {
            "name": f"{spec['model']['provider']}/{spec['model']['name']}",
            "refusal": model_refusal(policies, spec["model"]["provider"], spec["model"]["name"]),
        },
        "network": {
            "mode": spec["runtime"]["network"],
            "refusal": network_refusal(policies, spec["runtime"]["network"]),
        },
        "maxCostPerDayEur": float(cap),
        "maxCostPerDaySource": source,
        "tools": [a.as_dict() for a in tool_access(session, agent)],
    }
