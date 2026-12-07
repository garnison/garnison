"""Rendu des tableaux et des durées, à la manière de kubectl."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

KIND_ALIASES = {
    "agent": "agents",
    "agents": "agents",
    "ag": "agents",
    "tool": "tools",
    "tools": "tools",
    "secret": "secrets",
    "secrets": "secrets",
    "policy": "policies",
    "policies": "policies",
    "pol": "policies",
}
PLURAL_TO_KIND = {"agents": "Agent", "tools": "Tool", "secrets": "Secret", "policies": "Policy"}
KIND_TO_PLURAL = {v: k for k, v in PLURAL_TO_KIND.items()}


def age(iso: str | None, now: datetime | None = None) -> str:
    if not iso:
        return "-"
    delta = (now or datetime.now(UTC)) - datetime.fromisoformat(iso)
    s = max(int(delta.total_seconds()), 0)
    if s < 120:
        return f"{s}s"
    if s < 7200:
        return f"{s // 60}m"
    if s < 172800:
        return f"{s // 3600}h"
    return f"{s // 86400}d"


def _labels(d: dict[str, str] | None) -> str:
    return ",".join(f"{k}={v}" for k, v in (d or {}).items()) or "-"


def _cut(text: str, width: int = 48) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


Column = tuple[str, Callable[[dict[str, Any]], str]]

COLUMNS: dict[str, list[Column]] = {
    "agents": [
        ("NOM", lambda r: r["name"]),
        ("MODÈLE", lambda r: r.get("model", "-")),
        ("STATUT", lambda r: (r.get("status") or {}).get("phase") or "-"),
        ("RISK", lambda r: (r.get("risk") or {}).get("grade", "-")),
        ("PLANIFICATION", lambda r: r.get("schedule") or "manuel"),
        ("OUTILS", lambda r: str(len(r.get("tools") or []))),
        ("COÛT/JOUR", lambda r: budget_cell(r)),
        ("GÉN", lambda r: str(r["generation"])),
        ("ÂGE", lambda r: age(r.get("createdAt"))),
    ],
    "tools": [
        ("NOM", lambda r: r["name"]),
        ("TRANSPORT", lambda r: r.get("transport", "-")),
        ("ENDPOINT", lambda r: _cut(r.get("endpoint") or "-")),
        ("GÉN", lambda r: str(r["generation"])),
        ("ÂGE", lambda r: age(r.get("createdAt"))),
    ],
    "secrets": [
        ("NOM", lambda r: r["name"]),
        ("SOURCE", lambda r: r.get("source", "-")),
        ("GÉN", lambda r: str(r["generation"])),
        ("ÂGE", lambda r: age(r.get("createdAt"))),
    ],
    "policies": [
        ("NOM", lambda r: r["name"]),
        ("SÉLECTEUR", lambda r: _labels(r.get("selector"))),
        ("GÉN", lambda r: str(r["generation"])),
        ("ÂGE", lambda r: age(r.get("createdAt"))),
    ],
}


def eur(value: float | None) -> str:
    if value is None:
        return "-"
    if value == 0:
        return "0 €"
    if value < 0.0001:
        return f"{value:.6f} €".replace(".", ",")
    if value < 0.01:
        return f"{value:.4f} €".replace(".", ",")
    return f"{value:.2f} €".replace(".", ",")


def budget_cell(r: dict[str, Any]) -> str:
    b = r.get("budget")
    if not b:
        return "-"
    return f"{eur(b['spentTodayEur'])} / {eur(b['maxCostPerDayEur'])}"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    s = int(seconds)
    return f"{s}s" if s < 120 else f"{s // 60}m{s % 60:02d}s"


def runs_table(rows: list[dict[str, Any]]) -> str:
    cols: list[Column] = [
        ("RUN", lambda r: f"#{r['id']}"),
        ("AGENT", lambda r: r["agent"]),
        (
            "DÉCLENCHEUR",
            lambda r: {"manual": "manuel", "schedule": "planifié", "api": "api"}.get(
                r["trigger"], r["trigger"]
            ),
        ),
        ("STATUT", lambda r: r["status"]),
        (
            "DÉBUT",
            lambda r: (
                "il y a " + age(r.get("startedAt") or r.get("queuedAt"))
                if (r.get("startedAt") or r.get("queuedAt"))
                else "-"
            ),
        ),
        ("DURÉE", lambda r: duration(r.get("durationSeconds"))),
        ("TOKENS", lambda r: str(r["usage"]["inputTokens"] + r["usage"]["outputTokens"])),
        ("OUTILS", lambda r: str(r["usage"]["toolCalls"])),
        ("COÛT", lambda r: eur(r.get("costEur"))),
    ]
    cells = [[h for h, _ in cols]] + [[fn(r) for _, fn in cols] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(cols))]
    return "\n".join(
        "   ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip() for row in cells
    )


def grid(headers: list[str], rows: list[list[str]]) -> str:
    """Tableau simple à colonnes alignées."""
    cells = [headers] + [[str(c) for c in r] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    return "\n".join(
        "   ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip() for row in cells
    )


def table(
    plural: str, rows: list[dict[str, Any]], show_labels: bool = False, wide: bool = False
) -> str:
    cols = list(COLUMNS[plural])
    if wide and plural == "agents":
        cols.append(("RAISON", lambda r: _cut((r.get("status") or {}).get("reason") or "-", 60)))
    if show_labels or wide:
        cols.append(("LABELS", lambda r: _labels(r.get("labels"))))
    cells = [[h for h, _ in cols]] + [[fn(r) for _, fn in cols] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(cols))]
    lines = [
        "   ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip() for row in cells
    ]
    return "\n".join(lines)
