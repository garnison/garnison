"""Score de risque d'un agent : une note de A à F qui résume ce qu'il a le droit de faire.

Calculé sur les droits EFFECTIFS (policies et sélecteurs appliqués), à chaque lecture : un
changement d'outil ou de policy change donc aussi la note des agents concernés. Le barème est
volontairement simple et documenté (docs/guides/risque.md) ; chaque point est expliqué.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from .db import ResourceRow

# Verbes d'action reconnus (préfixe ou mot du nom de l'action MCP).
READ = re.compile(
    r"^(get|list|read|search|query|describe|fetch|show|find|view|count|lookup|stat|status|"
    r"targets|alerts|check|ping|info|catalog|directory|tree|head|cat|diff|log)"
)
DESTRUCTIVE = re.compile(r"(delete|remove|drop|destroy|purge|truncate|wipe|kill|revoke|erase)")

POINTS = {
    "write": 8,
    "destructive": 12,
    "write_gated": 2,
    "read": 1,
    "read_cap": 10,
    "network_open": 15,
    "tool_secret": 3,
    "mount": 2,
    "scheduled": 3,
    "budget_5": 5,
    "budget_20": 10,
}
GRADES = [(9, "A"), (19, "B"), (34, "C"), (54, "D"), (79, "E")]


def classify(action: str) -> str:
    """read | write | destructive. Inconnu : écriture, par prudence."""
    name = action.lower()
    words = re.split(r"[_\-.]", name)
    if any(DESTRUCTIVE.search(w) for w in words):
        return "destructive"
    if READ.match(name) or (words and READ.match(words[0])):
        return "read"
    return "write"


def grade(points: int) -> str:
    for limit, letter in GRADES:
        if points <= limit:
            return letter
    return "F"


@dataclass
class Risk:
    points: int = 0
    details: list[dict[str, Any]] = field(default_factory=list)

    def add(self, pts: int, reason: str, category: str) -> None:
        if pts:
            self.points += pts
            self.details.append({"points": pts, "reason": reason, "category": category})

    def as_dict(self) -> dict[str, Any]:
        return {
            "grade": grade(self.points),
            "points": self.points,
            "details": sorted(self.details, key=lambda d: -d["points"]),
        }


def score(
    session: Session, agent: ResourceRow, tools: dict[str, ResourceRow] | None = None
) -> dict:
    from sqlalchemy import select

    from .budget import daily_cap
    from .policies import tool_access

    if tools is None:
        tools = {
            t.name: t
            for t in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Tool"))
        }
    spec = agent.manifest["spec"]
    gated = set(((spec.get("approval") or {}).get("required_for")) or [])
    r = Risk()

    reads = 0
    for acc in tool_access(session, agent, tools):
        tool = tools.get(acc.tool)
        for action in acc.allowed:
            kind = classify(action)
            label = f"{acc.tool}.{action}"
            if kind == "read":
                reads += 1
            elif action in gated:
                r.add(
                    POINTS["write_gated"], f"{label} écrit, mais sur approbation humaine", "outils"
                )
            elif kind == "destructive":
                r.add(POINTS["destructive"], f"{label} peut supprimer, sans approbation", "outils")
            else:
                r.add(POINTS["write"], f"{label} écrit ou envoie, sans approbation", "outils")
        if tool is not None and acc.allowed:
            tspec = tool.manifest["spec"]
            if tspec.get("secretRef"):
                r.add(
                    POINTS["tool_secret"],
                    f"{acc.tool} agit avec le secret {tspec['secretRef']}",
                    "secrets",
                )
            if tspec.get("mounts"):
                r.add(POINTS["mount"], f"{acc.tool} lit des dossiers de l'hôte", "outils")
    if reads:
        r.add(
            min(reads * POINTS["read"], POINTS["read_cap"]),
            f"{reads} action(s) en lecture",
            "outils",
        )

    if (spec.get("runtime") or {}).get("network") == "open":
        r.add(POINTS["network_open"], "réseau open : accès à Internet et au réseau local", "réseau")
    if (spec.get("trigger") or {}).get("schedule"):
        r.add(POINTS["scheduled"], "planifié : agit sans qu'un humain le lance", "autonomie")
    cap, _ = daily_cap(session, agent)
    if cap > Decimal(20):
        r.add(POINTS["budget_20"], f"plafond du jour élevé ({cap} €)", "budget")
    elif cap > Decimal(5):
        r.add(POINTS["budget_5"], f"plafond du jour au-delà de 5 € ({cap} €)", "budget")
    return r.as_dict()
