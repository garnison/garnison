"""Versions des agents : historique, révision précise, retour arrière.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AgentRevisionRow


def changed_paths(old: Any, new: Any, prefix: str = "") -> list[str]:
    """Chemins des champs qui diffèrent entre deux manifestes (ex. spec.prompt.text)."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: list[str] = []
        for k in sorted(set(old) | set(new)):
            out += changed_paths(old.get(k), new.get(k), f"{prefix}.{k}" if prefix else k)
        return out
    return [] if old == new else [prefix or "(racine)"]


def as_dict(r: AgentRevisionRow, previous: AgentRevisionRow | None) -> dict[str, Any]:
    return {
        "revision": r.revision,
        "createdAt": r.created_at.isoformat() if r.created_at else None,
        "actor": r.actor,
        "note": r.note,
        "changes": changed_paths(previous.manifest, r.manifest) if previous else ["création"],
    }


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    def revisions(session: Session, name: str) -> list[AgentRevisionRow]:
        rows = list(
            session.scalars(
                select(AgentRevisionRow)
                .where(AgentRevisionRow.agent == name)
                .order_by(AgentRevisionRow.revision)
            )
        )
        if not rows:
            raise HTTPException(
                404,
                detail={"error": "not_found", "message": f"Aucune révision pour l'agent `{name}`."},
            )
        return rows

    @app.get("/v1/agents/{name}/revisions", dependencies=[admin])
    def history(name: str, session: DB) -> dict[str, Any]:
        """Historique des révisions d'un agent (la plus récente d'abord), champs modifiés."""
        rows = revisions(session, name)
        items = [as_dict(r, rows[i - 1] if i else None) for i, r in enumerate(rows)]
        return {"agent": name, "items": items[::-1]}

    @app.get("/v1/agents/{name}/revisions/{revision}", dependencies=[admin])
    def get_revision(name: str, revision: int, session: DB) -> dict[str, Any]:
        """Manifeste complet d'une révision."""
        rows = {r.revision: r for r in revisions(session, name)}
        r = rows.get(revision)
        if r is None:
            raise HTTPException(
                404,
                detail={
                    "error": "not_found",
                    "message": f"Révision {revision} introuvable "
                    f"(disponibles : {', '.join(map(str, rows))}).",
                },
            )
        return {"agent": name, "revision": revision, "manifest": r.manifest, "actor": r.actor,
                "createdAt": r.created_at.isoformat() if r.created_at else None}  # fmt: skip

    @app.post("/v1/agents/{name}/rollback", dependencies=[admin])
    def rollback(name: str, session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Revient au contenu d'une révision : crée une NOUVELLE révision identique à celle-ci."""
        from . import store
        from .api import _issue
        from .audit import record
        from .validation import validate_objects

        target = body.get("to")
        rows = {r.revision: r for r in revisions(session, name)}
        if not isinstance(target, int) or target not in rows:
            raise HTTPException(
                400,
                detail={
                    "error": "bad_revision",
                    "message": f"`to` : une révision existante ({', '.join(map(str, rows))}).",
                },
            )
        report = validate_objects([rows[target].manifest], source=f"révision {target}")
        if not report.ok:
            raise HTTPException(
                409,
                detail={
                    "error": "invalid_revision",
                    "message": f"La révision {target} n'est plus valide aujourd'hui.",
                    "issues": [_issue(i) for i in report.errors],
                },
            )
        current = store.get_row(session, "Agent", name)
        before = current.generation if current else None
        (result,) = store.apply(session, report.resources, note=f"retour à la révision {target}")
        if result.action != "unchanged":
            record(
                session, "agent.rollback", actor="admin", agent=name, target=f"Agent/{name}",
                action=f"r{target}",
                details={"from": before, "to": target, "generation": result.generation},
            )  # fmt: skip
        session.commit()
        return {
            "agent": name,
            "action": result.action,
            "generation": result.generation,
            "restored": target,
        }
