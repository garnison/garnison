"""Routes d'invocation : POST /v1/agents/{name}/invoke, /v1/invocations/{id},
/v1/chat/completions (compatible OpenAI) et gestion des clients API (admin).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import asyncio
import hmac
import time
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from . import invoke as I
from . import runs as R
from .audit import record
from .db import ApiClientRow, RunRow

SYNC_DEFAULT_S = 120
SYNC_MAX_S = 600
POLL_S = 0.5


def _fail(exc: I.InvokeError | R.RunError) -> HTTPException:
    headers = getattr(exc, "headers", None)
    return HTTPException(
        exc.status, detail={"error": exc.error, "message": str(exc)}, headers=headers
    )


class Caller:
    """Qui appelle : l'administrateur (client None) ou un client API."""

    def __init__(self, client: ApiClientRow | None):
        self.client = client

    @property
    def name(self) -> str:
        return f"client:{self.client.name}" if self.client else "admin"


def register(
    app: FastAPI,
    admin: Any,
    db: Callable[[], Iterator[Session]],
    sessions: sessionmaker,
    admin_token: str,
):
    DB = Annotated[Session, Depends(db)]
    bearer = HTTPBearer(auto_error=False)

    def caller(
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)], session: DB
    ) -> Caller:
        token = creds.credentials if creds else ""
        if token and hmac.compare_digest(token.encode(), admin_token.encode()):
            return Caller(None)
        client = I.verify_key(session, token) if token else None
        if client is None:
            raise HTTPException(
                401,
                detail={
                    "error": "unauthorized",
                    "message": "Clé API manquante, invalide ou révoquée.",
                    "hint": "En-tête Authorization: Bearer gsk.<client>.<secret> "
                    "(gsn apikey create <client>).",
                },
            )
        return Caller(client)

    Who = Annotated[Caller, Depends(caller)]

    def start(session: Session, who: Caller, agent: str, text: str, webhook: str | None) -> RunRow:
        row = R.agent_row(session, agent)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{agent}` introuvable."}
            )
        try:
            if who.client is not None:
                session.execute(  # sérialise les comptages de limites de ce client
                    select(ApiClientRow)
                    .where(ApiClientRow.name == who.client.name)
                    .with_for_update()
                )
                I.check_limits(session, who.client, agent)
            I.check_webhook(who.client, webhook)
        except I.InvokeError as exc:
            raise _fail(exc) from exc
        if row.phase == "paused":
            raise HTTPException(
                409,
                detail={
                    "error": "agent_paused",
                    "message": f"Agent `{agent}` en pause : {row.phase_reason}",
                },
            )
        try:
            run = R.create_run(session, agent, "api", input=text)
        except R.RunError as exc:
            raise _fail(exc) from exc
        run.client = who.client.name if who.client else None
        run.callback_url = webhook
        record(
            session, "run.queued", actor=who.name, agent=agent, run_id=run.id, action="api",
            details={"webhook": bool(webhook), "client": run.client},
        )  # fmt: skip
        session.commit()
        return run

    async def wait(run_id: int, timeout: float) -> RunRow:
        deadline = time.monotonic() + timeout

        def load() -> RunRow:
            with sessions() as s:
                return s.get(RunRow, run_id)

        run = await asyncio.to_thread(load)
        while run.status not in I.FINAL and time.monotonic() < deadline:
            await asyncio.sleep(POLL_S)
            run = await asyncio.to_thread(load)
        return run

    def view(run: RunRow) -> dict[str, Any]:
        from .runs_api import run_dict

        d = run_dict(run)
        keep = (
            "id", "agent", "status", "output", "error", "usage", "costEur", "queuedAt",
            "startedAt", "finishedAt", "durationSeconds",
        )  # fmt: skip
        out = {k: d[k] for k in keep}
        out["poll"] = f"/v1/invocations/{run.id}"
        if run.callback_url:
            out["webhook"] = {
                "status": run.webhook_status or "waiting",
                "attempts": run.webhook_attempts,
                "error": run.webhook_error,
            }
        return out

    def timeout_of(body: dict[str, Any]) -> float:
        raw = body.get("timeout", SYNC_DEFAULT_S)
        if not isinstance(raw, (int, float)) or raw <= 0:
            raise HTTPException(
                400, detail={"error": "bad_timeout", "message": "`timeout` : secondes > 0."}
            )
        return float(min(raw, SYNC_MAX_S))

    @app.post("/v1/agents/{name}/invoke")
    async def invoke(
        name: str, who: Who, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> Any:
        text = body.get("input")
        mode = body.get("mode", "sync")
        webhook = body.get("webhook")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(
                400, detail={"error": "bad_input", "message": "`input` (texte) est requis."}
            )
        if mode not in ("sync", "async"):
            raise HTTPException(
                400, detail={"error": "bad_mode", "message": "`mode` : sync ou async."}
            )
        timeout = timeout_of(body)
        run = start(session, who, name, text[:100_000], webhook)
        if mode == "async":
            return JSONResponse(view(run), status_code=202)
        run = await wait(run.id, timeout)
        return JSONResponse(view(run), status_code=200 if run.status in I.FINAL else 202)

    @app.get("/v1/invocations/{run_id}")
    def invocation(run_id: int, who: Who, session: DB) -> dict[str, Any]:
        run = session.get(RunRow, run_id)
        mine = run is not None and (who.client is None or (run.client == who.client.name))
        if not mine:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Invocation #{run_id} introuvable."}
            )
        return view(run)

    @app.post("/v1/chat/completions")
    async def chat_completions(
        who: Who, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> Any:
        """Compatible OpenAI : `model: "agent/<nom>"`. Non streamé ; la réponse est la sortie
        du run de l'agent."""

        def oa_error(status: int, message: str, code: str) -> JSONResponse:
            err = {"message": message, "type": "invalid_request_error", "code": code}
            return JSONResponse({"error": err}, status_code=status)

        model = str(body.get("model") or "")
        agent = model.removeprefix("agent/")
        if not model.startswith("agent/") or not agent:
            return oa_error(400, "`model` doit valoir `agent/<nom de l'agent>`.", "model_not_found")
        if body.get("stream"):
            return oa_error(400, "Le streaming n'est pas pris en charge.", "stream_unsupported")
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages:
            return oa_error(400, "`messages` est requis.", "bad_messages")
        text = transcript(messages)
        if not text:
            return oa_error(400, "Aucun message utilisateur.", "bad_messages")
        try:
            run = start(session, who, agent, text, None)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
            return oa_error(exc.status_code, detail["message"], detail.get("error", "error"))
        run = await wait(run.id, timeout_of(body))
        if run.status not in I.FINAL:
            return oa_error(
                504, f"Run #{run.id} toujours en cours : /v1/invocations/{run.id}.", "timeout"
            )
        if run.status != "succeeded":
            return oa_error(502, f"Run #{run.id} {run.status} : {run.error}", "agent_failed")
        return {
            "id": f"garnison-run-{run.id}",
            "object": "chat.completion",
            "created": int(run.finished_at.timestamp()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": run.output or ""},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": run.input_tokens,
                "completion_tokens": run.output_tokens,
                "total_tokens": run.input_tokens + run.output_tokens,
            },
        }

    # -- clients (administrateur) ----------------------------------------------------------

    @app.post("/v1/api-clients", dependencies=[admin])
    def create_client(session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        try:
            row, key = I.create_client(
                session,
                str(body.get("name") or ""),
                list(body.get("agents") or []),
                list(body.get("webhookAllow") or []),
                I.parse_rate(body.get("rate", "10/m"), "m"),
                I.parse_rate(body.get("quota", "200/d"), "d"),
                rotate=bool(body.get("rotate")),
            )
        except I.InvokeError as exc:
            raise _fail(exc) from exc
        record(
            session, "apikey.rotated" if body.get("rotate") else "apikey.created", actor="admin",
            target=f"client/{row.name}", details={"agents": row.agents},
        )  # fmt: skip
        session.commit()
        return {**I.client_dict(row), "key": key, "webhookSecret": row.webhook_secret}

    @app.get("/v1/api-clients", dependencies=[admin])
    def list_clients(session: DB) -> dict[str, Any]:
        rows = session.scalars(select(ApiClientRow).order_by(ApiClientRow.name))
        return {"items": [I.client_dict(r, session) for r in rows]}

    @app.delete("/v1/api-clients/{name}", dependencies=[admin])
    def revoke_client(name: str, session: DB) -> dict[str, Any]:
        row = session.get(ApiClientRow, name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Client `{name}` introuvable."}
            )
        row.revoked_at = R._now()
        record(session, "apikey.revoked", actor="admin", target=f"client/{name}")
        session.commit()
        return {"name": name, "revoked": True}


def transcript(messages: list[Any]) -> str:
    """Messages OpenAI → entrée du run. Un seul message utilisateur : tel quel ; sinon la
    conversation est transmise, le dernier message utilisateur étant la demande."""
    norm = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        content = m.get("content")
        if isinstance(content, list):  # parties [{type: text, text: …}]
            content = "\n".join(
                p.get("text", "")
                for p in content
                if isinstance(p, dict) and p.get("type") == "text"
            )
        if isinstance(content, str) and content.strip():
            norm.append((str(m.get("role") or "user"), content.strip()))
    users = [c for r, c in norm if r == "user"]
    if not users:
        return ""
    if len(norm) == 1:
        return users[0]
    lines = ["Conversation transmise par l'appelant :"]
    lines += [f"[{role}] {content}" for role, content in norm[:-1]]
    lines += ["", "Demande :", norm[-1][1]]
    return "\n".join(lines)
