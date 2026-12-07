"""Chat en direct avec un agent.

Chaque message est un run (trigger « chat ») exécuté dans le conteneur de l'agent : mêmes
passerelles, policies, budget, approbations, checkpoints et audit que pour une tâche. La
session garde l'historique (format du fournisseur) ; le worker le reçoit au début du tour et
le renvoie à la fin. La page suit le tour en direct par SSE, dans un format commun :
message, tool_call, tool_result, approval, cost, status.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import asyncio
import json
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from .db import ChatSessionRow, RunEventRow, RunRow

ACTIVE = ("queued", "running")
MAX_HISTORY = 200  # messages gardés dans la session (les plus anciens sont oubliés)


def store_turn(session: Session, run: RunRow, conversation: Any) -> None:
    """Fin d'un tour : l'historique renvoyé par le worker devient celui de la session."""
    cs = session.get(ChatSessionRow, run.session_id)
    if cs is None:
        return
    if isinstance(conversation, dict) and isinstance(conversation.get("messages"), list):
        cs.messages = conversation["messages"][-MAX_HISTORY:]
        cs.family = conversation.get("family") or cs.family
    cs.turns += 1
    cs.cost_eur = (cs.cost_eur or Decimal(0)) + (run.cost_eur or Decimal(0))
    cs.updated_at = datetime.now(UTC)
    if not cs.title and run.input:
        cs.title = run.input.strip().splitlines()[0][:80]


def normalize(e: RunEventRow, run: RunRow) -> dict[str, Any] | None:
    """Événement de run → format commun du chat (None : sans intérêt pour la conversation)."""
    data = e.data or {}
    base = {"id": e.id, "runId": run.id, "ts": e.ts.isoformat() if e.ts else None}
    t = e.type
    if t == "message":
        return {
            **base,
            "type": "message",
            "role": "assistant",
            "text": data.get("text") or e.message,
        }
    if t == "tool.call":
        return {
            **base,
            "type": "tool_call",
            "tool": data.get("tool"),
            "args": data.get("args"),
            "text": e.message,
        }
    if t == "tool.result":
        return {
            **base, "type": "tool_result", "tool": data.get("tool"), "error": bool(data.get("error")),
            "text": data.get("text") or e.message,
        }  # fmt: skip
    if t in ("approval.waiting", "approval.decided"):
        return {
            **base,
            "type": "approval",
            "approval": data.get("approval"),
            "status": data.get("status") or "pending",
            "text": e.message,
        }
    if t in ("run.failed", "model.truncated", "checkpoint.failed", "tool.unavailable"):
        return {**base, "type": "notice", "level": e.level, "text": e.message}
    return None


def run_view(run: RunRow) -> dict[str, Any]:
    return {
        "runId": run.id,
        "status": run.status,
        "input": run.input,
        "output": run.output,
        "error": run.error,
        "costEur": float(run.cost_eur or 0),
        "tokens": (run.input_tokens or 0) + (run.output_tokens or 0),
        "toolCalls": run.tool_calls or 0,
        "queuedAt": run.queued_at.isoformat() if run.queued_at else None,
    }


def session_view(cs: ChatSessionRow) -> dict[str, Any]:
    return {
        "id": cs.id,
        "agent": cs.agent,
        "title": cs.title,
        "turns": cs.turns,
        "costEur": float(cs.cost_eur or 0),
        "modelOverride": cs.model_override,
        "createdBy": cs.created_by,
        "createdAt": cs.created_at.isoformat() if cs.created_at else None,
        "updatedAt": cs.updated_at.isoformat() if cs.updated_at else None,
    }


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]], sessions: sessionmaker):
    DB = Annotated[Session, Depends(db)]

    def get_session(session: Session, sid: int) -> ChatSessionRow:
        cs = session.get(ChatSessionRow, sid)
        if cs is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Conversation #{sid} introuvable."}
            )
        return cs

    @app.post("/v1/agents/{name}/sessions", dependencies=[admin])
    def create_session(
        name: str, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        """Ouvre une conversation avec un agent."""
        from . import runs as R
        from .audit import CURRENT_ACTOR

        if R.agent_row(session, name) is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        cs = ChatSessionRow(
            agent=name, title=((body or {}).get("title") or None), messages=[],
            created_by=CURRENT_ACTOR.get() or "admin",
        )  # fmt: skip
        session.add(cs)
        session.commit()
        return session_view(cs)

    @app.get("/v1/agents/{name}/sessions", dependencies=[admin])
    def list_sessions(name: str, session: DB) -> dict[str, Any]:
        """Conversations d'un agent, la plus récente d'abord."""
        rows = session.scalars(
            select(ChatSessionRow)
            .where(ChatSessionRow.agent == name)
            .order_by(ChatSessionRow.updated_at.desc())
            .limit(50)
        )
        return {"items": [session_view(r) for r in rows]}

    @app.get("/v1/sessions/{sid}", dependencies=[admin])
    def get_chat(sid: int, session: DB) -> dict[str, Any]:
        """Une conversation : ses tours (message, statut, coût) et leurs événements."""
        cs = get_session(session, sid)
        runs = list(
            session.scalars(select(RunRow).where(RunRow.session_id == sid).order_by(RunRow.id))
        )
        from .db import ModelUsageRow
        from .model_switch import effective, label
        from .runs import agent_row

        usage = session.execute(
            select(ModelUsageRow.run_id, ModelUsageRow.provider, ModelUsageRow.model,
                   ModelUsageRow.cost_eur, ModelUsageRow.input_tokens, ModelUsageRow.output_tokens)
            .where(ModelUsageRow.run_id.in_([r.id for r in runs] or [0]))
        ).all()  # fmt: skip
        by_model: dict[str, dict[str, Any]] = {}
        per_run: dict[int, list[str]] = {}
        for run_id, provider, model, cost, inp, out in usage:
            key = f"{provider}/{model}"
            m = by_model.setdefault(key, {"model": key, "costEur": 0.0, "calls": 0, "tokens": 0})
            m["costEur"] += float(cost or 0)
            m["calls"] += 1
            m["tokens"] += (inp or 0) + (out or 0)
            if key not in per_run.setdefault(run_id, []):
                per_run[run_id].append(key)
        turns = []
        for r in runs:
            evs = session.scalars(
                select(RunEventRow).where(RunEventRow.run_id == r.id).order_by(RunEventRow.id)
            )
            turns.append({
                **run_view(r), "models": per_run.get(r.id, []),
                "events": [x for x in (normalize(e, r) for e in evs) if x],
            })  # fmt: skip
        row = agent_row(session, cs.agent)
        agent_model = label(effective(session, row, None)[0]) if row else None
        choices: list[str] = []
        if row is not None:
            from .models import parse_model_ref

            declared = row.manifest["spec"]["model"]
            for m in (declared, *(parse_model_ref(f) for f in declared.get("fallback") or []),
                      row.model_override, cs.model_override):  # fmt: skip
                if m and label(m) not in choices:
                    choices.append(label(m))
        return {
            **session_view(cs), "exchanges": turns,
            "model": label(cs.model_override) or agent_model, "agentModel": agent_model,
            "costByModel": sorted(by_model.values(), key=lambda m: -m["costEur"]),
            "modelChoices": choices,
        }  # fmt: skip

    @app.post("/v1/sessions/{sid}/messages", dependencies=[admin])
    def send(sid: int, session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Envoie un message : un run de chat de l'agent, sous ses règles habituelles."""
        from . import runs as R
        from .audit import record

        cs = get_session(session, sid)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(400, detail={"error": "bad_input", "message": "`text` est requis."})
        row = R.agent_row(session, cs.agent)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{cs.agent}` supprimé."}
            )
        if row.phase == "paused":
            raise HTTPException(
                409,
                detail={"error": "agent_paused", "message": f"Agent en pause : {row.phase_reason}"},
            )
        busy = session.scalar(
            select(RunRow.id).where(RunRow.session_id == sid, RunRow.status.in_(ACTIVE))
        )
        if busy:
            raise HTTPException(
                409, detail={"error": "busy", "message": f"L'agent répond encore (run #{busy})."}
            )
        run = R.create_run(session, cs.agent, "chat", input=text[:20_000])
        run.session_id = sid
        run.model_override = cs.model_override  # choisi dans le chat : effectif à ce tour
        if cs.model_override:
            run.model = f"{cs.model_override['provider']}/{cs.model_override['name']}"
        cs.updated_at = datetime.now(UTC)
        record(session, "run.queued", actor="admin", agent=cs.agent, run_id=run.id, action="chat",
               details={"session": sid})  # fmt: skip
        session.commit()
        return run_view(run)

    @app.get("/v1/sessions/{sid}/stream", dependencies=[admin])
    async def stream(
        request: Request, sid: int, after: Annotated[int, Query()] = 0
    ) -> StreamingResponse:
        """SSE : les événements de la conversation, en direct (après l'événement `after`)."""

        def fetch(cursor: int, statuses: dict[int, str]):
            with sessions() as s:
                runs = {r.id: r for r in s.scalars(select(RunRow).where(RunRow.session_id == sid))}
                out = []
                if runs:
                    evs = s.scalars(
                        select(RunEventRow)
                        .where(RunEventRow.run_id.in_(list(runs)), RunEventRow.id > cursor)
                        .order_by(RunEventRow.id)
                        .limit(200)
                    ).all()
                    for e in evs:
                        cursor = e.id
                        if (x := normalize(e, runs[e.run_id])) is not None:
                            out.append(x)
                for rid, r in runs.items():
                    if statuses.get(rid) != r.status:
                        statuses[rid] = r.status
                        out.append({"type": "status", **run_view(r)})
                        if r.status in ("succeeded", "failed", "cancelled"):
                            out.append({"type": "cost", "runId": rid, "costEur": float(r.cost_eur or 0),
                                        "tokens": (r.input_tokens or 0) + (r.output_tokens or 0)})  # fmt: skip
                return cursor, out

        from .i18n import current, translate_payload

        lang = current()  # la langue de la requête ; le flux se poursuit après le middleware

        async def gen():
            cursor, statuses, beat = after, {}, time.monotonic()
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                cursor, items = await asyncio.to_thread(fetch, cursor, statuses)
                for it in items:
                    it = translate_payload(it, lang)
                    yield f"event: chat\ndata: {json.dumps(it, ensure_ascii=False)}\n\n"
                if time.monotonic() - beat > 15:
                    yield ": ping\n\n"
                    beat = time.monotonic()
                await asyncio.sleep(0.4)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.delete("/v1/sessions/{sid}", dependencies=[admin])
    def delete_session(sid: int, session: DB) -> dict[str, Any]:
        """Supprime une conversation (les runs et l'audit restent)."""
        cs = get_session(session, sid)
        session.delete(cs)
        session.commit()
        return {"id": sid, "deleted": True}
