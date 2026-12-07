"""Journal d'audit : qui a fait quoi, quand, pour combien. En ajout seul et chaîné.

- Ajout seul : un déclencheur PostgreSQL refuse toute modification ou suppression.
- Chaînage : chaque ligne porte l'empreinte SHA-256 de son contenu et de la ligne précédente.
  Toute altération (même par quelqu'un qui contournerait le déclencheur) casse la chaîne,
  et `verify` indique la première ligne touchée.
- Les écritures sont sérialisées par un verrou consultatif de transaction : plusieurs
  services (API, passerelle modèles, réconciliateur) écrivent dans la même chaîne.
"""

from __future__ import annotations

import hashlib
import json
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db import AuditEventRow

AUDIT_LOCK_ID = 7_320_518

# Acteur délégué de la requête en cours (ex. « mcp:claude ») : posé par un middleware de
# l'API quand un client authentifié en admin déclare agir pour le compte d'un outil
# (en-tête X-Garnison-Actor). Les actions « admin » sont alors attribuées à cet acteur.
CURRENT_ACTOR: ContextVar[str | None] = ContextVar("garnison_actor", default=None)
ACTOR_RE = re.compile(r"^[a-z]{2,12}:[a-z0-9][a-z0-9._-]{0,40}$")
GENESIS = "0" * 64


def _canonical(row: AuditEventRow) -> str:
    cost = (
        None if row.cost_eur is None else str(Decimal(row.cost_eur).quantize(Decimal("0.000001")))
    )
    payload = {
        "ts": row.ts.astimezone(UTC).isoformat(timespec="microseconds"),
        "actor": row.actor,
        "agent": row.agent,
        "kind": row.kind,
        "target": row.target,
        "action": row.action,
        "result": row.result,
        "cost": cost,
        "duration": row.duration_ms,
        "run": row.run_id,
        "details": row.details,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(prev: str, row: AuditEventRow) -> str:
    return hashlib.sha256((prev + _canonical(row)).encode()).hexdigest()


def record(
    session: Session,
    kind: str,
    *,
    actor: str,
    agent: str | None = None,
    target: str | None = None,
    action: str | None = None,
    result: str = "ok",
    cost_eur: Decimal | float | None = None,
    duration_ms: int | None = None,
    run_id: int | None = None,
    details: dict[str, Any] | None = None,
    ts: datetime | None = None,
) -> AuditEventRow:
    """Ajoute une ligne au journal, dans la transaction de l'appelant."""
    if actor == "admin" and (delegate := CURRENT_ACTOR.get()):
        actor = delegate
    session.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": AUDIT_LOCK_ID})
    prev = session.scalar(select(AuditEventRow.hash).order_by(AuditEventRow.id.desc()).limit(1))
    row = AuditEventRow(
        ts=(ts or datetime.now(UTC)).astimezone(UTC),
        actor=actor[:64],
        agent=agent,
        kind=kind,
        target=target,
        action=action,
        result=result,
        cost_eur=None if cost_eur is None else Decimal(str(cost_eur)).quantize(Decimal("0.000001")),
        duration_ms=duration_ms,
        run_id=run_id,
        details=details or None,
        prev_hash=prev or GENESIS,
    )
    row.hash = compute_hash(row.prev_hash, row)
    session.add(row)
    session.flush()
    return row


def verify(session: Session) -> dict[str, Any]:
    """Recalcule toute la chaîne. Renvoie la première ligne altérée, s'il y en a une."""
    prev = GENESIS
    count = 0
    for row in session.scalars(select(AuditEventRow).order_by(AuditEventRow.id)).yield_per(1000):
        count += 1
        if row.prev_hash != prev:
            return {"ok": False, "checked": count, "brokenAt": row.id, "reason": "lien rompu"}
        if compute_hash(prev, row) != row.hash:
            return {"ok": False, "checked": count, "brokenAt": row.id, "reason": "contenu modifié"}
        prev = row.hash
    return {"ok": True, "checked": count, "brokenAt": None, "lastHash": prev}


def as_dict(row: AuditEventRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "ts": row.ts.isoformat(),
        "actor": row.actor,
        "agent": row.agent,
        "kind": row.kind,
        "target": row.target,
        "action": row.action,
        "result": row.result,
        "costEur": None if row.cost_eur is None else float(row.cost_eur),
        "durationMs": row.duration_ms,
        "runId": row.run_id,
        "details": row.details,
        "hash": row.hash,
    }
