"""Routes HTTP des runs : côté administrateur (/v1/runs…) et côté agent (/v1/agent/…).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from . import runs as R
from .audit import record
from .db import RunEventRow, RunRow
from .i18n import default_lang


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def run_dict(run: RunRow) -> dict[str, Any]:
    duration = None
    if run.started_at and run.finished_at:
        duration = round((run.finished_at - run.started_at).total_seconds(), 1)
    return {
        "id": run.id,
        "agent": run.agent,
        "generation": run.generation,
        "trigger": run.trigger,
        "status": run.status,
        "model": run.model,
        "input": run.input,
        "output": run.output,
        "error": run.error,
        "usage": {
            "inputTokens": run.input_tokens,
            "outputTokens": run.output_tokens,
            "toolCalls": run.tool_calls,
        },
        "scheduledFor": _iso(run.scheduled_for),
        "queuedAt": _iso(run.queued_at),
        "startedAt": _iso(run.started_at),
        "finishedAt": _iso(run.finished_at),
        "durationSeconds": duration,
        "costEur": float(run.cost_eur or 0),
        "resumes": run.resumes or 0,
        "resumeFrom": run.resume_from,
        "client": run.client,
        "sessionId": run.session_id,
        "webhook": None
        if not run.callback_url
        else {"status": run.webhook_status or "waiting", "attempts": run.webhook_attempts},
    }


def event_dict(e: RunEventRow) -> dict[str, Any]:
    return {
        "id": e.id,
        "ts": _iso(e.ts),
        "type": e.type,
        "level": e.level,
        "message": e.message,
        "data": e.data,
    }


def _fail(exc: R.RunError) -> HTTPException:
    return HTTPException(exc.status, detail={"error": exc.error, "message": str(exc)})


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]], sessions: sessionmaker):
    DB = Annotated[Session, Depends(db)]
    bearer = HTTPBearer(auto_error=False)

    def require_agent(
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        agent = None
        if creds is not None:
            with sessions() as s:
                agent = R.verify_agent_token(s, creds.credentials)
        if agent is None:
            raise HTTPException(
                401,
                detail={"error": "unauthorized", "message": "Jeton d'agent manquant ou invalide."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        return agent

    AgentName = Annotated[str, Depends(require_agent)]
    app.state.agent_dep = Depends(require_agent)

    def own_run(session: Session, run_id: int, agent: str) -> RunRow:
        run = R.get_run(session, run_id)
        if run is None or run.agent != agent:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        return run

    # --- Administration -----------------------------------------------------------------

    @app.post("/v1/agents/{name}/runs", dependencies=[admin], status_code=201)
    def start_run(
        name: str, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        text = (body or {}).get("input")
        if text is not None and not isinstance(text, str):
            raise HTTPException(
                400, detail={"error": "bad_input", "message": "`input` doit être un texte."}
            )
        try:
            run = R.create_run(session, name, "manual", input=text)
        except R.RunError as exc:
            raise _fail(exc) from exc
        record(session, "run.queued", actor="admin", agent=name, run_id=run.id, action="manual")
        session.commit()
        return run_dict(run)

    @app.post("/v1/agents/pause-all", dependencies=[admin])
    def pause_all(session: DB, reason: str | None = None) -> dict[str, Any]:
        """Arrêt d'urgence : tous les agents en pause. Le réconciliateur supprime aussitôt
        leurs conteneurs et clôt les runs en cours ; les runs en attente sont annulés."""
        from sqlalchemy import select

        from .db import ResourceRow, RunRow

        why = "Arrêt d'urgence (gsn pause --all)" + (f" : {reason}" if reason else ".")
        paused = []
        for row in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent")):
            if row.phase != "paused":
                row.phase = "paused"
                row.phase_changed_at = R._now()
                row.paused_until = None
                row.phase_reason = why
                paused.append(row.name)
        queued = list(session.scalars(select(RunRow).where(RunRow.status == "queued")))
        for run in queued:
            R.cancel_run(session, run)
            run.error = why
        record(
            session,
            "emergency.stop",
            actor="admin",
            action="pause-all",
            details={"agents": paused, "cancelledRuns": [r.id for r in queued], "reason": reason},
        )
        session.commit()
        return {"paused": paused, "cancelledRuns": len(queued), "reason": why}

    @app.post("/v1/agents/resume-all", dependencies=[admin])
    def resume_all(session: DB) -> dict[str, Any]:
        from sqlalchemy import select

        from .db import ResourceRow

        resumed = []
        for row in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent")):
            if row.phase == "paused":
                row.phase = "pending"
                row.phase_changed_at = R._now()
                row.paused_until = None
                row.phase_reason = "Reprise générale (gsn resume --all)."
                resumed.append(row.name)
        record(session, "emergency.resume", actor="admin", action="resume-all",
               details={"agents": resumed})  # fmt: skip
        session.commit()
        return {"resumed": resumed}

    @app.post("/v1/agents/{name}/pause", dependencies=[admin])
    def pause(name: str, session: DB) -> dict[str, Any]:
        row = R.agent_row(session, name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        row.phase = "paused"
        row.phase_changed_at = R._now()
        row.paused_until = None
        row.phase_reason = "Mis en pause à la main (gsn pause)."
        record(session, "agent.pause", actor="admin", agent=name, action="manual")
        session.commit()
        return {"agent": name, "phase": row.phase, "reason": row.phase_reason}

    @app.post("/v1/agents/{name}/resume", dependencies=[admin])
    def resume(
        name: str,
        session: DB,
        from_: Annotated[int | None, Query(alias="from")] = None,
        run_id: Annotated[int | None, Query(alias="run")] = None,
    ) -> dict[str, Any]:
        resumed_run = None
        if from_ is not None or run_id is not None:
            resumed_run = _requeue(session, name, run_id, from_)
        if resumed_run is not None and (
            (row := R.agent_row(session, name)) is not None and row.phase != "paused"
        ):
            session.commit()
            return {"agent": name, "phase": row.phase, "warning": None, "run": resumed_run}
        out = _resume_agent(name, session)
        if resumed_run is not None:
            out["run"] = resumed_run
        return out

    def _requeue(session: Session, name: str, run_id: int | None, seq: int | None):
        from sqlalchemy import select

        from .db import RunCheckpointRow

        if run_id is not None:
            run = session.get(RunRow, run_id)
            if run is None or run.agent != name:
                raise HTTPException(
                    404,
                    detail={
                        "error": "not_found",
                        "message": f"Run #{run_id} introuvable pour {name}.",
                    },
                )
        else:
            run = session.scalars(
                select(RunRow)
                .where(
                    RunRow.agent == name,
                    RunRow.id.in_(select(RunCheckpointRow.run_id)),
                )
                .order_by(RunRow.id.desc())
                .limit(1)
            ).one_or_none()
            if run is None:
                raise HTTPException(
                    404,
                    detail={
                        "error": "no_checkpoint",
                        "message": f"Aucun run de `{name}` n'a de checkpoint.",
                    },
                )
        try:
            R.requeue_from(session, run, seq)
        except R.RunError as exc:
            raise _fail(exc) from exc
        record(
            session,
            "run.resumed",
            actor="admin",
            agent=name,
            run_id=run.id,
            action="manual",
            details={"from": run.resume_from},
        )
        return {"id": run.id, "resumeFrom": run.resume_from}

    def _resume_agent(name: str, session: Session) -> dict[str, Any]:
        from .budget import daily_cap, spent_today
        from .pricing import format_eur

        row = R.agent_row(session, name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        if row.phase != "paused":
            raise HTTPException(
                409,
                detail={"error": "not_paused", "message": f"Agent `{name}` n'est pas en pause."},
            )
        row.phase = "pending"
        row.phase_changed_at = R._now()
        row.paused_until = None
        row.phase_reason = "Reprise demandée (gsn resume)."
        cap, _ = daily_cap(session, row)
        spent = spent_today(session, name)
        record(session, "agent.resume", actor="admin", agent=name, action="manual")
        session.commit()
        warning = None
        if spent >= cap:
            warning = (
                f"Budget du jour déjà atteint ({format_eur(spent)} sur {format_eur(cap)}) : "
                "l'agent se remettra en pause au premier appel. Augmente `limits.maxCostPerDay`."
            )
        return {"agent": name, "phase": row.phase, "warning": warning}

    @app.get("/v1/tool-calls", dependencies=[admin])
    def tool_calls(
        session: DB,
        agent: Annotated[str | None, Query()] = None,
        run: Annotated[int | None, Query()] = None,
        denied: Annotated[bool, Query()] = False,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        from sqlalchemy import select

        from .db import ToolCallRow

        stmt = select(ToolCallRow).order_by(ToolCallRow.ts.desc(), ToolCallRow.id.desc())
        if agent:
            stmt = stmt.where(ToolCallRow.agent == agent)
        if run is not None:
            stmt = stmt.where(ToolCallRow.run_id == run)
        if denied:
            stmt = stmt.where(ToolCallRow.allowed.is_(False))
        rows = session.scalars(stmt.limit(limit))
        return {
            "items": [
                {
                    "ts": _iso(c.ts),
                    "agent": c.agent,
                    "runId": c.run_id,
                    "tool": c.tool,
                    "action": c.action,
                    "allowed": c.allowed,
                    "httpStatus": c.http_status,
                    "reason": c.reason,
                    "error": c.error,
                    "durationMs": c.duration_ms,
                }
                for c in rows
            ]
        }

    @app.get("/v1/runs", dependencies=[admin])
    def list_runs(
        session: DB,
        agent: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 20,
    ) -> dict[str, Any]:
        return {"items": [run_dict(r) for r in R.list_runs(session, agent, limit)]}

    @app.get("/v1/runs/{run_id}", dependencies=[admin])
    def get_run(run_id: int, session: DB) -> dict[str, Any]:
        run = R.get_run(session, run_id)
        if run is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        return run_dict(run)

    @app.get("/v1/runs/{run_id}/events", dependencies=[admin])
    def get_events(
        run_id: int, session: DB, after: Annotated[int, Query(ge=0)] = 0
    ) -> dict[str, Any]:
        run = R.get_run(session, run_id)
        if run is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        events = R.events_after(session, run_id, after)
        return {"run": run_dict(run), "items": [event_dict(e) for e in events]}

    @app.post("/v1/runs/{run_id}/cancel", dependencies=[admin])
    def cancel(run_id: int, session: DB) -> dict[str, Any]:
        run = R.get_run(session, run_id)
        if run is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        try:
            R.cancel_run(session, run)
        except R.RunError as exc:
            raise _fail(exc) from exc
        record(session, "run.cancelled", actor="admin", agent=run.agent, run_id=run.id)
        session.commit()
        return run_dict(run)

    # --- Côté agent -------------------------------------------------------------------

    @app.post("/v1/agent/runs/next")
    def claim(agent: AgentName, session: DB, wait: Annotated[float, Query(ge=0, le=25)] = 0) -> Any:
        """Attente longue (`wait` secondes) : un run créé pendant l'attente (message de chat,
        run manuel) est pris aussitôt, sans attendre le prochain tour d'interrogation."""
        import time as _time

        deadline = _time.monotonic() + wait
        while True:
            row = R.agent_row(session, agent)
            if row is None:
                raise HTTPException(
                    404, detail={"error": "not_found", "message": f"Agent `{agent}` supprimé."}
                )
            # Agent en pause (à la main ou budget) : ses runs restent en file jusqu'à la reprise.
            run = None if row.phase == "paused" else R.claim_next(session, agent)
            if run is not None or _time.monotonic() >= deadline:
                break
            session.rollback()
            _time.sleep(0.5)
        if row.phase == "paused":
            session.rollback()
            return Response(status_code=204)
        if run is not None:
            record(
                session,
                "run.started",
                actor=f"agent:{agent}",
                agent=agent,
                run_id=run.id,
                action=run.trigger,
                details={"generation": run.generation, "model": run.model},
            )
        session.commit()
        if run is None:
            return Response(status_code=204)
        tools: dict[str, Any] = {}
        from .store import get_row

        for grant in row.manifest["spec"]["tools"]:
            tool = get_row(session, "Tool", grant["ref"])
            tools[grant["ref"]] = tool.manifest["spec"] if tool else None
        return {
            "run": run_dict(run),
            "agent": {"name": row.name, "generation": row.generation, "spec": row.manifest["spec"]},
            "tools": tools,
            "timezone": str(R.timezone()),
            "language": default_lang(),
            "resume": R.resume_payload(session, run),
            "session": _session_payload(session, run),
        }

    def _session_payload(session: Session, run: RunRow) -> dict[str, Any] | None:
        if run.session_id is None:
            return None
        from .db import ChatSessionRow

        cs = session.get(ChatSessionRow, run.session_id)
        if cs is None:
            return None
        return {"id": cs.id, "family": cs.family, "messages": cs.messages or [], "turns": cs.turns}

    @app.post("/v1/agent/runs/{run_id}/checkpoint")
    def post_checkpoint(
        run_id: int, agent: AgentName, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        run = own_run(session, run_id, agent)
        try:
            cp = R.save_checkpoint(session, run, body)
        except R.RunError as exc:
            raise _fail(exc) from exc
        session.commit()
        return {"seq": cp.seq}

    @app.get("/v1/runs/{run_id}/checkpoints", dependencies=[admin])
    def list_checkpoints(run_id: int, session: DB) -> dict[str, Any]:
        from sqlalchemy import select

        from .db import RunCheckpointRow

        if session.get(RunRow, run_id) is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        rows = session.scalars(
            select(RunCheckpointRow)
            .where(RunCheckpointRow.run_id == run_id)
            .order_by(RunCheckpointRow.seq)
        )
        return {
            "items": [
                {
                    "seq": c.seq,
                    "createdAt": _iso(c.created_at),
                    "kind": c.kind,
                    "step": c.step,
                    "usage": {
                        "inputTokens": c.input_tokens,
                        "outputTokens": c.output_tokens,
                        "toolCalls": c.tool_calls,
                    },
                    "sizeBytes": c.size_bytes,
                    "messages": len(c.state.get("messages") or []),
                }
                for c in rows
            ]
        }

    @app.post("/v1/agent/runs/{run_id}/events")
    def post_events(
        run_id: int, agent: AgentName, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        run = own_run(session, run_id, agent)
        events = body.get("events")
        if not isinstance(events, list):
            raise HTTPException(
                400, detail={"error": "bad_events", "message": "`events` doit être une liste."}
            )
        values = app.state.secrets.plaintexts(session) if hasattr(app.state, "secrets") else []
        from .secrets_store import mask

        clean = []
        for e in events:
            if isinstance(e, dict):
                e = {**e, "message": mask(str(e.get("message", "")), values)}
                clean.append(e)
        n = R.add_events(session, run, clean)
        session.commit()
        return {"accepted": n}

    @app.post("/v1/agent/runs/{run_id}/finish")
    def finish(
        run_id: int, agent: AgentName, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        run = own_run(session, run_id, agent)
        values = app.state.secrets.plaintexts(session) if hasattr(app.state, "secrets") else []
        from .secrets_store import mask

        body = {
            **body,
            "output": mask(body.get("output"), values),
            "error": mask(body.get("error"), values),
        }
        try:
            R.finish_run(session, run, body)
        except R.RunError as exc:
            raise _fail(exc) from exc
        from .invoke import mark_finished

        mark_finished(run)
        if run.session_id is not None:
            from .chat import store_turn

            store_turn(session, run, body.get("conversation"))
        duration = None
        if run.started_at and run.finished_at:
            duration = int((run.finished_at - run.started_at).total_seconds() * 1000)
        record(
            session,
            "run.finished",
            actor=f"agent:{agent}",
            agent=agent,
            run_id=run.id,
            result="ok" if run.status == "succeeded" else "failed",
            action=run.status,
            cost_eur=run.cost_eur,
            duration_ms=duration,
            details={
                "inputTokens": run.input_tokens,
                "outputTokens": run.output_tokens,
                "toolCalls": run.tool_calls,
                "error": run.error,
            },
        )
        session.commit()
        return run_dict(run)
