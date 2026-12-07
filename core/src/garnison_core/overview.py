"""Vue d'ensemble : les indicateurs de la page d'accueil du tableau de bord.

Un seul appel (`GET /v1/overview?days=14`) : état des agents, consommation du jour et de la
veille, séries par jour (coût, runs, appels), ce qui demande attention, prochains runs.
Volumes modestes : on agrège en Python par jour local (GARNISON_TIMEZONE).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .budget import daily_cap, local_day
from .db import ApprovalRow, ModelUsageRow, ResourceRow, RunRow, ToolCallRow
from .runs import next_fire, timezone


def build(session: Session, days: int = 14, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    tz = timezone()
    today = local_day(now)
    first = today - timedelta(days=days - 1)
    start = datetime(first.year, first.month, first.day, tzinfo=tz).astimezone(UTC)
    day_list = [first + timedelta(days=i) for i in range(days)]

    def day_of(ts: datetime) -> date:
        return ts.astimezone(tz).date()

    # -- séries par jour -----------------------------------------------------------------
    series: dict[date, dict[str, Any]] = {
        d: {"cost": Decimal(0), "modelCalls": 0, "tokens": 0, "runsOk": 0, "runsFailed": 0,
            "toolCalls": 0, "denied": 0}
        for d in day_list
    }  # fmt: skip
    cost_by_agent: dict[str, Decimal] = defaultdict(Decimal)
    for u in session.scalars(select(ModelUsageRow).where(ModelUsageRow.day >= first)):
        s = series.get(u.day)
        if s is None:
            continue
        s["cost"] += u.cost_eur or 0
        s["modelCalls"] += 1
        s["tokens"] += (u.input_tokens or 0) + (u.output_tokens or 0)
        if u.day == today:
            cost_by_agent[u.agent] += u.cost_eur or 0
    for r in session.scalars(
        select(RunRow).where(
            RunRow.finished_at >= start, RunRow.status.in_(("succeeded", "failed"))
        )
    ):
        s = series.get(day_of(r.finished_at))
        if s is not None:
            s["runsOk" if r.status == "succeeded" else "runsFailed"] += 1
    for c in session.scalars(select(ToolCallRow).where(ToolCallRow.ts >= start)):
        s = series.get(day_of(c.ts))
        if s is not None:
            s["toolCalls"] += 1
            s["denied"] += 0 if c.allowed else 1

    # -- agents ---------------------------------------------------------------------------
    agents = list(session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent")))
    phases: dict[str, int] = defaultdict(int)
    attention: list[dict[str, Any]] = []
    upcoming: list[dict[str, Any]] = []
    cap_total = Decimal(0)
    for a in agents:
        phases[a.phase or "pending"] += 1
        cap, _ = daily_cap(session, a)
        cap_total += cap
        spent = cost_by_agent.get(a.name, Decimal(0))
        if a.phase == "failed":
            attention.append(
                {"agent": a.name, "level": "critical", "message": a.phase_reason or "En échec."}
            )
        elif a.phase == "paused":
            attention.append(
                {"agent": a.name, "level": "warning", "message": a.phase_reason or "En pause."}
            )
        elif cap > 0 and spent / cap >= Decimal("0.7"):
            attention.append({
                "agent": a.name, "level": "warning",
                "message": f"{int(spent / cap * 100)} % du budget du jour consommé.",
            })  # fmt: skip
        expr = (a.manifest["spec"].get("trigger") or {}).get("schedule")
        if expr and a.phase != "paused":
            with suppress(Exception):  # expression déjà validée ; ne bloque pas la page
                upcoming.append(
                    {"agent": a.name, "at": next_fire(expr, now).isoformat(), "schedule": expr}
                )
    upcoming.sort(key=lambda x: x["at"])

    # -- runs du jour, échecs récents, approbations, webhooks ---------------------------------
    t0 = datetime(today.year, today.month, today.day, tzinfo=tz).astimezone(UTC)
    running = session.scalar(select(func.count()).where(RunRow.status == "running")) or 0
    queued = session.scalar(select(func.count()).where(RunRow.status == "queued")) or 0
    recent_failed = (
        select(RunRow)
        .where(RunRow.status == "failed", RunRow.finished_at >= now - timedelta(hours=24))
        .order_by(RunRow.finished_at.desc())
        .limit(5)
    )
    for r in session.scalars(recent_failed):
        attention.append({
            "agent": r.agent, "level": "critical", "runId": r.id,
            "message": f"Run #{r.id} en échec : {(r.error or '')[:140]}",
        })  # fmt: skip
    pending = list(session.scalars(select(ApprovalRow).where(ApprovalRow.status == "pending")))
    for p in pending:
        attention.append({
            "agent": p.agent, "level": "warning", "approval": p.id,
            "message": f"Approbation en attente : {p.tool}.{p.action}",
        })  # fmt: skip
    webhooks_failed = session.scalar(
        select(func.count()).where(RunRow.webhook_status == "failed", RunRow.finished_at >= t0)
    ) or 0  # fmt: skip
    if webhooks_failed:
        attention.append(
            {
                "agent": None,
                "level": "warning",
                "message": f"{webhooks_failed} webhook(s) non livré(s) aujourd'hui.",
            }
        )

    order = {"critical": 0, "warning": 1}
    attention.sort(key=lambda x: order.get(x["level"], 2))

    def day_payload(d: date) -> dict[str, Any]:
        s = series[d]
        return {
            "day": d.isoformat(),
            **{k: (float(v) if isinstance(v, Decimal) else v) for k, v in s.items()},
        }

    yesterday = today - timedelta(days=1)
    return {
        "generatedAt": now.isoformat(),
        "timezone": str(tz),
        "agents": {
            "total": len(agents),
            "running": phases.get("running", 0),
            "paused": phases.get("paused", 0),
            "failed": phases.get("failed", 0),
            "pending": phases.get("pending", 0),
        },
        "runs": {"running": running, "queued": queued},
        "today": day_payload(today),
        "yesterday": day_payload(yesterday) if yesterday in series else None,
        "capTotalEur": float(cap_total),
        "pendingApprovals": len(pending),
        "series": [day_payload(d) for d in day_list],
        "topAgents": [
            {"agent": a, "costEur": float(c)}
            for a, c in sorted(cost_by_agent.items(), key=lambda x: -x[1])[:5]
        ],
        "attention": attention[:12],
        "upcoming": upcoming[:6],
    }


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    @app.get("/v1/overview", dependencies=[admin])
    def overview(session: DB, days: Annotated[int, Query(ge=2, le=90)] = 14) -> dict[str, Any]:
        """Indicateurs de la vue d'ensemble du tableau de bord."""
        return build(session, days)
