"""Accès à l'état voulu : apply, lecture, suppression."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ResourceRow
from .models import Agent, Resource

Action = Literal["created", "configured", "unchanged"]


@dataclass(frozen=True)
class ApplyResult:
    kind: str
    name: str
    action: Action
    generation: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "action": self.action,
            "generation": self.generation,
        }


def _find(session: Session, kind: str, name: str, *, lock: bool = False) -> ResourceRow | None:
    stmt = select(ResourceRow).where(ResourceRow.kind == kind, ResourceRow.name == name)
    if lock:
        stmt = stmt.with_for_update()
    return session.scalars(stmt).one_or_none()


def _last_revision(session: Session, agent: str) -> int:
    from sqlalchemy import func as sqlfunc

    from .db import AgentRevisionRow

    return session.scalar(
        select(sqlfunc.coalesce(sqlfunc.max(AgentRevisionRow.revision), 0)).where(
            AgentRevisionRow.agent == agent
        )
    )


def _revision(session: Session, row: ResourceRow, note: str | None) -> None:
    from .audit import CURRENT_ACTOR
    from .db import AgentRevisionRow

    session.add(
        AgentRevisionRow(
            agent=row.name,
            revision=row.generation,
            manifest=row.manifest,
            actor=CURRENT_ACTOR.get() or "admin",
            note=note,
        )
    )


def apply(
    session: Session, resources: list[Resource], note: str | None = None
) -> list[ApplyResult]:
    """Enregistre l'état voulu. L'appelant gère la transaction (commit ou rollback).

    Chaque création ou modification d'agent ajoute une révision (historique)."""
    results: list[ApplyResult] = []
    for res in resources:
        manifest = res.model_dump(mode="json")
        row = _find(session, res.kind, res.metadata.name, lock=True)
        if row is None:
            # un agent recréé reprend la numérotation après sa dernière révision
            first = _last_revision(session, res.metadata.name) + 1 if isinstance(res, Agent) else 1
            row = ResourceRow(
                kind=res.kind,
                name=res.metadata.name,
                manifest=manifest,
                labels=dict(res.metadata.labels),
                generation=first,
            )
            if isinstance(res, Agent):
                row.phase = "pending"
                row.phase_reason = "En attente du réconciliateur."
                row.phase_changed_at = datetime.now(UTC)
            session.add(row)
            results.append(ApplyResult(res.kind, res.metadata.name, "created", row.generation))
            if isinstance(res, Agent):
                _revision(session, row, note)
        elif row.manifest == manifest:
            results.append(ApplyResult(res.kind, res.metadata.name, "unchanged", row.generation))
        else:
            row.manifest = manifest
            row.labels = dict(res.metadata.labels)
            row.generation += 1
            results.append(ApplyResult(res.kind, res.metadata.name, "configured", row.generation))
            if isinstance(res, Agent):
                _revision(session, row, note)
    session.flush()
    return results


def list_rows(
    session: Session, kind: str, selector: dict[str, str] | None = None
) -> list[ResourceRow]:
    stmt = select(ResourceRow).where(ResourceRow.kind == kind).order_by(ResourceRow.name)
    if selector:
        stmt = stmt.where(ResourceRow.labels.contains(selector))
    return list(session.scalars(stmt))


def get_row(session: Session, kind: str, name: str) -> ResourceRow | None:
    return _find(session, kind, name)


def delete(session: Session, kind: str, name: str) -> bool:
    row = _find(session, kind, name, lock=True)
    if row is None:
        return False
    session.delete(row)
    session.flush()
    return True
