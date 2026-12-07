"""Replay : rejouer pas à pas une conversation ou un run, et le partager expurgé.

La chronologie est reconstruite depuis ce qui est déjà enregistré (événements des runs,
entrées et sorties, checkpoints) : rien de plus à collecter pendant l'exécution. Chaque étape
est reliée au checkpoint qui la couvre. Un lien de partage (signé, révocable, avec expiration)
ouvre une version expurgée : valeurs des secrets et formes de clés connues masquées partout.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import hashlib
import secrets
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .chat import normalize
from .db import ChatSessionRow, RunCheckpointRow, RunEventRow, RunRow, ShareLinkRow

SHARE_DAYS = 7
SHARE_MAX_DAYS = 90


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def timeline(session: Session, runs: list[RunRow]) -> list[dict[str, Any]]:
    """Étapes ordonnées : message de l'utilisateur, événements de l'agent, fin du tour."""
    steps: list[dict[str, Any]] = []
    for run in runs:
        cps = list(
            session.scalars(
                select(RunCheckpointRow)
                .where(RunCheckpointRow.run_id == run.id)
                .order_by(RunCheckpointRow.seq)
            )
        )

        def checkpoint_at(ts: datetime | None, cps=cps, run=run) -> dict[str, int] | None:
            best = None
            for c in cps:
                if ts is None or c.created_at <= ts:
                    best = c
            return {"runId": run.id, "seq": best.seq} if best else None

        if run.input:
            steps.append(
                {
                    "ts": _iso(run.queued_at),
                    "runId": run.id,
                    "type": "message",
                    "role": "user",
                    "text": run.input,
                }
            )
        events = session.scalars(
            select(RunEventRow).where(RunEventRow.run_id == run.id).order_by(RunEventRow.id)
        )
        last_said = None
        for e in events:
            n = normalize(e, run)
            if n is None:
                continue
            n.pop("id", None)
            n["checkpoint"] = checkpoint_at(e.ts)
            if n["type"] == "message":
                last_said = n.get("text")
            steps.append(n)
        if (
            run.status == "succeeded"
            and run.output
            and run.output.strip() != (last_said or "").strip()
        ):
            steps.append(
                {
                    "ts": _iso(run.finished_at),
                    "runId": run.id,
                    "type": "message",
                    "role": "assistant",
                    "text": run.output,
                }
            )
        steps.append({
            "ts": _iso(run.finished_at or run.started_at or run.queued_at), "runId": run.id, "type": "turn_end",
            "status": run.status, "error": run.error, "costEur": float(run.cost_eur or 0),
            "tokens": (run.input_tokens or 0) + (run.output_tokens or 0), "toolCalls": run.tool_calls or 0,
            "checkpoint": checkpoint_at(None),
        })  # fmt: skip
    first = next((s["ts"] for s in steps if s.get("ts")), None)
    t0 = datetime.fromisoformat(first) if first else None
    prev = 0
    for i, s in enumerate(steps):
        s["i"] = i
        # Horodatages de sources différentes (horloge de la base, du serveur) : quelques ms
        # d'écart peuvent inverser deux étapes ; le rejeu, lui, ne recule jamais.
        s["offsetMs"] = prev = max(
            prev,
            int((datetime.fromisoformat(s["ts"]) - t0).total_seconds() * 1000)
            if (t0 and s.get("ts"))
            else 0,
        )
    return steps


def redact(value: Any, secret_values: list[str]) -> Any:
    """Masque partout (textes, arguments, résultats) les valeurs des secrets et les clés connues."""
    from .secrets_store import mask

    if isinstance(value, str):
        return mask(value, secret_values)
    if isinstance(value, list):
        return [redact(v, secret_values) for v in value]
    if isinstance(value, dict):
        return {k: redact(v, secret_values) for k, v in value.items()}
    return value


def build(session: Session, kind: str, target: int) -> dict[str, Any]:
    if kind == "session":
        cs = session.get(ChatSessionRow, target)
        if cs is None:
            raise HTTPException(
                404,
                detail={"error": "not_found", "message": f"Conversation #{target} introuvable."},
            )
        runs = list(
            session.scalars(select(RunRow).where(RunRow.session_id == target).order_by(RunRow.id))
        )
        title, agent = cs.title or f"Conversation #{target}", cs.agent
    elif kind == "run":
        run = session.get(RunRow, target)
        if run is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{target} introuvable."}
            )
        runs, title, agent = [run], f"Run #{target}", run.agent
    else:
        raise HTTPException(
            400, detail={"error": "bad_kind", "message": "`kind` : session ou run."}
        )
    steps = timeline(session, runs)
    return {
        "kind": kind, "id": target, "agent": agent, "title": title, "steps": steps,
        "durationMs": steps[-1]["offsetMs"] if steps else 0,
        "costEur": round(sum(float(r.cost_eur or 0) for r in runs), 6),
        "toolCalls": sum(1 for s in steps if s["type"] == "tool_call"),
    }  # fmt: skip


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    def secret_values(session: Session) -> list[str]:
        return app.state.secrets.plaintexts(session) if hasattr(app.state, "secrets") else []

    @app.get("/v1/sessions/{sid}/replay", dependencies=[admin])
    def replay_session(sid: int, session: DB) -> dict[str, Any]:
        """Chronologie d'une conversation, étape par étape (checkpoint de chaque étape)."""
        return build(session, "session", sid)

    @app.get("/v1/runs/{run_id}/replay", dependencies=[admin])
    def replay_run(run_id: int, session: DB) -> dict[str, Any]:
        """Chronologie d'un run, étape par étape."""
        return build(session, "run", run_id)

    @app.post("/v1/replays", dependencies=[admin])
    def share(session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Crée un lien de partage (lecture seule, expurgé) ; le jeton n'est affiché qu'ici."""
        from .audit import CURRENT_ACTOR, record

        kind, target = body.get("kind"), body.get("id")
        days = body.get("days", SHARE_DAYS)
        if (
            not isinstance(target, int)
            or not isinstance(days, int)
            or not 1 <= days <= SHARE_MAX_DAYS
        ):
            raise HTTPException(
                400,
                detail={
                    "error": "bad_request",
                    "message": f"`id` (entier) et `days` (1 à {SHARE_MAX_DAYS}) attendus.",
                },
            )
        build(session, kind, target)  # vérifie que la cible existe
        token = secrets.token_urlsafe(24)
        link = ShareLinkRow(
            kind=kind, target=target, token_hash=_hash(token), created_by=CURRENT_ACTOR.get() or "admin",
            expires_at=datetime.now(UTC) + timedelta(days=days),
        )  # fmt: skip
        session.add(link)
        session.flush()
        record(
            session,
            "replay.shared",
            actor="admin",
            target=f"{kind}/{target}",
            details={"link": link.id, "days": days},
        )
        session.commit()
        return {
            "id": link.id,
            "token": token,
            "path": f"/ui/partage/{token}",
            "expiresAt": _iso(link.expires_at),
        }

    @app.get("/v1/replays", dependencies=[admin])
    def list_links(session: DB) -> dict[str, Any]:
        """Liens de partage : cible, expiration, vues (jamais le jeton)."""
        rows = session.scalars(select(ShareLinkRow).order_by(ShareLinkRow.id.desc()).limit(100))
        now = datetime.now(UTC)
        return {"items": [{
            "id": r.id, "kind": r.kind, "target": r.target, "createdAt": _iso(r.created_at), "expiresAt": _iso(r.expires_at),
            "views": r.views, "active": r.revoked_at is None and r.expires_at > now,
        } for r in rows]}  # fmt: skip

    @app.delete("/v1/replays/{link_id}", dependencies=[admin])
    def revoke(link_id: int, session: DB) -> dict[str, Any]:
        """Révoque un lien de partage : il cesse aussitôt de fonctionner."""
        from .audit import record

        r = session.get(ShareLinkRow, link_id)
        if r is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Lien #{link_id} introuvable."}
            )
        r.revoked_at = datetime.now(UTC)
        record(
            session,
            "replay.revoked",
            actor="admin",
            target=f"{r.kind}/{r.target}",
            details={"link": r.id},
        )
        session.commit()
        return {"id": link_id, "revoked": True}

    @app.get("/v1/public/replays/{token}")
    def public_replay(token: str, session: DB) -> dict[str, Any]:
        """Replay partagé, SANS authentification : lecture seule et expurgé."""
        r = session.scalar(select(ShareLinkRow).where(ShareLinkRow.token_hash == _hash(token)))
        if r is None or r.revoked_at is not None or r.expires_at <= datetime.now(UTC):
            raise HTTPException(
                404,
                detail={
                    "error": "not_found",
                    "message": "Lien de partage inconnu, expiré ou révoqué.",
                },
            )
        r.views += 1
        data = build(session, r.kind, r.target)
        session.commit()
        values = secret_values(session)
        return {**redact(data, values), "shared": True, "expiresAt": _iso(r.expires_at)}
