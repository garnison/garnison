"""Routes liées à la passerelle MCP : jeton des agents et catalogue des outils.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session

from . import mcpgw
from .store import get_row


def load_signer() -> mcpgw.Signer | None:
    """Clé de signature des jetons MCP ; écrit le JWKS lu par la passerelle."""
    key_file = os.environ.get("GARNISON_SIGNING_KEY_FILE")
    if not key_file:
        return None
    signer = mcpgw.Signer.load_or_create(Path(key_file))
    jwks_file = os.environ.get("GARNISON_MCP_JWKS_FILE")
    if jwks_file:
        signer.write_jwks(Path(jwks_file))
    return signer


async def _list_via_gateway(url: str, token: str) -> list[dict[str, Any]]:
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=20)
    async with Client(streamable_http_client(url, http_client=http)) as client:
        tools = (await client.list_tools()).tools
    return [{"name": t.name, "description": t.description or ""} for t in tools]


def register(
    app: FastAPI,
    admin: Any,
    agent_dep: Any,
    db: Callable[[], Iterator[Session]],
    signer: mcpgw.Signer | None,
    list_tools: Callable[..., Any] = _list_via_gateway,
):
    DB = Annotated[Session, Depends(db)]
    agent_mcp_url = os.environ.get("GARNISON_AGENT_MCP_URL", "http://garnison-mcp:3000/mcp")
    control_mcp_url = os.environ.get("GARNISON_MCP_URL", agent_mcp_url)

    def need_signer() -> mcpgw.Signer:
        if signer is None:
            raise HTTPException(
                503,
                detail={
                    "error": "mcp_disabled",
                    "message": "Passerelle MCP non configurée (GARNISON_SIGNING_KEY_FILE absent).",
                },
            )
        return signer

    @app.post("/v1/agent/mcp-token")
    def mcp_token(agent: Annotated[str, agent_dep]) -> dict[str, Any]:
        s = need_signer()
        return {
            "token": s.token(agent),
            "expiresIn": mcpgw.TOKEN_TTL_S,
            "url": agent_mcp_url,
        }

    @app.post("/v1/agent/tokens")
    def agent_tokens(agent: Annotated[str, agent_dep]) -> dict[str, Any]:
        """Jetons courts de l'agent : passerelle MCP et passerelle modèles."""
        s = need_signer()
        return {
            "expiresIn": mcpgw.TOKEN_TTL_S,
            "mcp": {"token": s.token(agent), "url": agent_mcp_url},
            "models": {"token": s.token(agent, audience=mcpgw.MODELS_AUDIENCE)},
        }

    @app.get("/v1/tools/{name}/catalog", dependencies=[admin])
    async def catalog(name: str, session: DB) -> dict[str, Any]:
        tool = get_row(session, "Tool", name)
        if tool is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Tool `{name}` introuvable."}
            )
        access = mcpgw.access_for(session, tool)
        s = need_signer()
        actions: list[dict[str, Any]] | None = None
        error = None
        try:
            lister = getattr(app.state, "mcp_list_tools", None) or list_tools
            listed = await lister(control_mcp_url, s.token(mcpgw.CATALOG_SUBJECT, ttl=60))
            prefix = f"{name}_"
            actions = [
                {"name": t["name"][len(prefix) :], "description": t["description"]}
                for t in listed
                if t["name"].startswith(prefix)
            ]
        except Exception as exc:  # noqa: BLE001 - le catalogue est informatif
            error = f"Passerelle MCP injoignable ou outil indisponible : {type(exc).__name__}"
        return {"tool": name, "actions": actions, "error": error, "access": access}
