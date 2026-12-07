"""Budgets quotidiens des agents : dépense du jour, plafond effectif, pause et reprise."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import ModelUsageRow, ResourceRow
from .pricing import format_eur, money_to_eur
from .runs import timezone
from .units import parse_money

DEFAULT_MAX_COST_PER_DAY = "1 EUR"


def local_day(now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(timezone()).date()


def next_midnight(now: datetime | None = None) -> datetime:
    tz = timezone()
    local = (now or datetime.now(UTC)).astimezone(tz)
    return datetime.combine(local.date() + timedelta(days=1), time(0, 0), tzinfo=tz)


def spent_today(session: Session, agent: str, now: datetime | None = None) -> Decimal:
    total = session.scalar(
        select(func.coalesce(func.sum(ModelUsageRow.cost_eur), 0)).where(
            ModelUsageRow.agent == agent, ModelUsageRow.day == local_day(now)
        )
    )
    return Decimal(total or 0)


def spent_by_agent(session: Session, now: datetime | None = None) -> dict[str, Decimal]:
    rows = session.execute(
        select(ModelUsageRow.agent, func.sum(ModelUsageRow.cost_eur))
        .where(ModelUsageRow.day == local_day(now))
        .group_by(ModelUsageRow.agent)
    )
    return {agent: Decimal(total or 0) for agent, total in rows}


def _cap_eur(raw: str | None) -> Decimal | None:
    if not raw:
        return None
    m = parse_money(raw)
    return money_to_eur(m.amount, m.currency)


def default_cap() -> Decimal:
    return _cap_eur(os.environ.get("GARNISON_DEFAULT_MAX_COST_PER_DAY", DEFAULT_MAX_COST_PER_DAY))


def daily_cap(session: Session, agent: ResourceRow) -> tuple[Decimal, str]:
    """Plafond effectif du jour en euros, et son origine.

    Le budget de l'agent (ou le défaut s'il n'en déclare pas), abaissé par toute Policy
    dont le sélecteur correspond aux labels de l'agent.
    """
    own = _cap_eur(agent.manifest["spec"]["limits"].get("maxCostPerDay"))
    cap, source = (own, "agent") if own is not None else (default_cap(), "défaut")
    policies = session.scalars(select(ResourceRow).where(ResourceRow.kind == "Policy"))
    labels = agent.labels or {}
    for pol in policies:
        spec = pol.manifest["spec"]
        selector = spec.get("selector") or {}
        if any(labels.get(k) != v for k, v in selector.items()):
            continue
        pcap = _cap_eur((spec.get("limits") or {}).get("maxCostPerDay"))
        if pcap is not None and pcap < cap:
            cap, source = pcap, f"policy {pol.name}"
    return cap, source


def pause_for_budget(agent: ResourceRow, spent: Decimal, cap: Decimal, now: datetime | None = None):
    now = now or datetime.now(UTC)
    agent.phase = "paused"
    agent.phase_changed_at = now
    agent.paused_until = next_midnight(now)
    agent.phase_reason = (
        f"Budget du jour atteint : {format_eur(spent)} sur {format_eur(cap)}. "
        "Reprise automatique à minuit."
    )


def resume_due(agent: ResourceRow, now: datetime | None = None) -> bool:
    """Reprise automatique : vraie si la pause budgétaire est arrivée à échéance."""
    now = now or datetime.now(UTC)
    if agent.phase != "paused" or agent.paused_until is None or now < agent.paused_until:
        return False
    agent.phase = "pending"
    agent.phase_changed_at = now
    agent.paused_until = None
    agent.phase_reason = "Reprise automatique : nouveau budget du jour."
    return True
