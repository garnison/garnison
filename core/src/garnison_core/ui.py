"""Tableau de bord web : session cookie, flux d'événements (SSE), carte des accès, fichiers
de l'interface (React, construite dans l'image et servie sur /ui).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import asyncio
import hashlib
import hmac
import json
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

COOKIE = "garnison_session"
SESSION_S = 12 * 3600
SSE_POLL_S = 1.0
SSE_FAST_S = 0.3  # carte en direct : un appel d'outil s'affiche en moins d'une seconde
SSE_HEARTBEAT_S = 15.0


def _mac(admin_token: str, exp: int) -> str:
    key = hashlib.sha256(b"garnison-ui-session:" + admin_token.encode()).digest()
    return hmac.new(key, str(exp).encode(), hashlib.sha256).hexdigest()


def make_session(admin_token: str, now: float | None = None) -> str:
    exp = int((now or time.time()) + SESSION_S)
    return f"v1.{exp}.{_mac(admin_token, exp)}"


def session_ok(request: Request, admin_token: str) -> bool:
    """Cookie signé avec une clé dérivée du jeton admin : changer le jeton ferme les sessions."""
    raw = request.cookies.get(COOKIE) or ""
    parts = raw.split(".")
    if len(parts) != 3 or parts[0] != "v1" or not parts[1].isdigit():
        return False
    exp = int(parts[1])
    return exp > time.time() and hmac.compare_digest(parts[2], _mac(admin_token, exp))


def _server(tool: Any) -> str:
    """Le serveur MCP derrière un Tool : conteneur géré par Garnison, ou hôte externe."""
    from urllib.parse import urlparse

    spec = tool.manifest["spec"]
    if spec.get("transport") == "stdio" or spec.get("image"):
        return f"garnison-tool-{tool.name}"
    return urlparse(spec.get("url") or "").netloc or "?"


def _grade(session: Any, agent: Any, tools: dict) -> str:
    from .risk import score

    return score(session, agent, tools)["grade"]


def ui_dir() -> Path | None:
    raw = os.environ.get("GARNISON_UI_DIR")
    p = Path(raw) if raw else Path(__file__).parent / "ui_dist"
    return p if (p / "index.html").exists() else None


def register(
    app: FastAPI,
    admin: Any,
    db: Callable[[], Iterator[Session]],
    sessions: sessionmaker,
    admin_token: str,
):
    DB = Annotated[Session, Depends(db)]

    # -- session ---------------------------------------------------------------------------

    @app.post("/v1/session")
    def login(request: Request, body: Annotated[dict[str, Any], Body()]) -> JSONResponse:
        token = str(body.get("token") or "")
        if not token or not hmac.compare_digest(token.encode(), admin_token.encode()):
            time.sleep(0.5)  # freine les essais
            raise HTTPException(
                401, detail={"error": "unauthorized", "message": "Jeton d'administration invalide."}
            )
        resp = JSONResponse({"ok": True, "expiresIn": SESSION_S})
        resp.set_cookie(
            COOKIE,
            make_session(admin_token),
            max_age=SESSION_S,
            httponly=True,
            samesite="strict",
            # derrière un proxy HTTPS (tailscale serve, NPM) : X-Forwarded-Proto
            secure="https"
            in (request.url.scheme, request.headers.get("x-forwarded-proto", "").split(",")[0]),
            path="/",
        )
        return resp

    @app.get("/v1/session")
    def whoami(request: Request) -> dict[str, Any]:
        return {"authenticated": session_ok(request, admin_token)}

    @app.delete("/v1/session")
    def logout() -> JSONResponse:
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(COOKIE, path="/")
        return resp

    # -- carte des accès -------------------------------------------------------------------

    @app.get("/v1/access-map", dependencies=[admin])
    def access_map(session: DB) -> dict[str, Any]:
        """Qui peut appeler quoi : agents × outils, avec les actions accordées, refusées et
        soumises à approbation."""
        from .db import ResourceRow
        from .mcpgw import gated_actions
        from .policies import tool_access
        from .risk import classify

        agents = list(
            session.scalars(
                select(ResourceRow).where(ResourceRow.kind == "Agent").order_by(ResourceRow.name)
            )
        )
        tools = list(
            session.scalars(
                select(ResourceRow).where(ResourceRow.kind == "Tool").order_by(ResourceRow.name)
            )
        )
        by_name = {t.name: t for t in tools}
        links = []
        for a in agents:
            gated = set(gated_actions(a))
            for acc in tool_access(session, a, by_name):
                links.append(
                    {
                        "agent": a.name,
                        "tool": acc.tool,
                        "allowed": [x for x in acc.allowed if x not in gated],
                        "approval": [x for x in acc.allowed if x in gated],
                        "denied": acc.denied,
                        "problem": acc.problem,
                        # lecture, écriture ou suppression (même classement que le score de risque)
                        "kinds": {x: classify(x) for x in acc.requested},
                    }
                )
        return {
            "agents": [
                {
                    "name": a.name,
                    "phase": a.phase,
                    "network": a.manifest["spec"]["runtime"]["network"],
                    "risk": _grade(session, a, by_name),
                }
                for a in agents
            ],
            "tools": [
                {
                    "name": t.name,
                    "managed": bool(
                        t.manifest["spec"].get("image") or t.manifest["spec"].get("command")
                    ),
                    "phase": t.phase,
                    "server": _server(t),
                    "secret": t.manifest["spec"].get("secretRef"),
                }
                for t in tools
            ],
            "links": links,
        }

    # -- flux d'événements -----------------------------------------------------------------

    @app.get("/v1/events", dependencies=[admin])
    async def events(
        request: Request,
        agent: Annotated[str | None, Query()] = None,
        after: Annotated[int | None, Query()] = None,
        runs: Annotated[bool, Query()] = False,
    ) -> StreamingResponse:
        """Server-Sent Events : chaque nouvel événement d'audit, en direct (flux du tableau de
        bord). `after` reprend après un id ; par défaut, seulement les nouveaux."""
        from . import audit
        from .db import AuditEventRow

        def fetch(cursor: int | None) -> tuple[int, list[dict[str, Any]]]:
            with sessions() as s:
                if cursor is None:
                    last = s.scalar(select(AuditEventRow.id).order_by(AuditEventRow.id.desc()))
                    return last or 0, []
                stmt = (
                    select(AuditEventRow)
                    .where(AuditEventRow.id > cursor)
                    .order_by(AuditEventRow.id)
                    .limit(200)
                )
                rows = list(s.scalars(stmt))
                out = [audit.as_dict(r) for r in rows if agent is None or r.agent == agent]
                return (rows[-1].id if rows else cursor), out

        def fetch_runs(cursor: int | None) -> tuple[int, list[dict[str, Any]]]:
            """Appels d'outils envoyés par le runtime au moment même de l'appel (la carte les
            affiche sans attendre le relevé du journal de la passerelle)."""
            from .db import RunEventRow, RunRow

            with sessions() as s:
                newest = s.scalar(select(RunEventRow.id).order_by(RunEventRow.id.desc())) or 0
                if cursor is None:
                    return newest, []
                rows = s.execute(
                    select(RunEventRow, RunRow.agent)
                    .join(RunRow, RunRow.id == RunEventRow.run_id)
                    .where(
                        RunEventRow.id > cursor, RunEventRow.type.in_(("tool.call", "tool.result"))
                    )
                    .order_by(RunEventRow.id)
                    .limit(200)
                ).all()
                out = [
                    {
                        "id": e.id, "runId": e.run_id, "agent": ag, "type": e.type,
                        "tool": (e.data or {}).get("tool"), "error": bool((e.data or {}).get("error")),
                        "ts": e.ts.isoformat() if e.ts else None,
                    }
                    for e, ag in rows
                    if agent is None or ag == agent
                ]  # fmt: skip
                return (rows[-1][0].id if len(rows) == 200 else newest), out

        async def stream():
            cursor = after
            run_cursor: int | None = None
            last_beat = time.monotonic()
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                cursor, items = await asyncio.to_thread(fetch, cursor)
                for item in items:
                    data = json.dumps(item, ensure_ascii=False)
                    yield f"id: {item['id']}\nevent: audit\ndata: {data}\n\n"
                if runs:
                    run_cursor, rev = await asyncio.to_thread(fetch_runs, run_cursor)
                    for item in rev:
                        yield f"event: run\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
                if time.monotonic() - last_beat > SSE_HEARTBEAT_S:
                    yield ": ping\n\n"
                    last_beat = time.monotonic()
                await asyncio.sleep(SSE_FAST_S if runs else SSE_POLL_S)

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)

    # -- fichiers de l'interface -----------------------------------------------------------

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/ui/")

    @app.get("/ui", include_in_schema=False)
    @app.get("/ui/{path:path}", include_in_schema=False)
    def ui(path: str = "") -> Any:
        base = ui_dir()
        if base is None:
            return JSONResponse(
                {
                    "error": "ui_missing",
                    "message": "Interface non construite (dossier web/ : npm run build).",
                },
                status_code=404,
            )
        target = (base / path).resolve()
        if path and target.is_file() and base.resolve() in target.parents:
            cache = (
                "public, max-age=31536000, immutable" if "/assets/" in f"/{path}" else "no-cache"
            )
            return FileResponse(target, headers={"Cache-Control": cache})
        # application monopage : toute autre route renvoie index.html
        return FileResponse(base / "index.html", headers={"Cache-Control": "no-cache"})
