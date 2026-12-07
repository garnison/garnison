"""Pont MCP stdio → HTTP (garnison/mcp-bridge).

Lance la commande d'un serveur MCP en stdio (GARNISON_MCP_COMMAND, JSON) et l'expose en
streamable HTTP, sans état, pour la passerelle Garnison. Seuls les outils sont relayés :
pas de ressources ni de prompts.
"""

from __future__ import annotations

import json
import os
import shlex
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from mcp import Client, StdioServerParameters, types
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings

_upstream: dict[str, Any] = {}


def _command() -> list[str]:
    raw = os.environ.get("GARNISON_MCP_COMMAND", "")
    if not raw:
        raise SystemExit("GARNISON_MCP_COMMAND missing: the stdio MCP server command (JSON).")
    try:
        cmd = json.loads(raw)
    except json.JSONDecodeError:
        cmd = shlex.split(raw)
    if not isinstance(cmd, list) or not cmd:
        raise SystemExit("GARNISON_MCP_COMMAND must be a non-empty list.")
    return [str(x) for x in cmd]


@asynccontextmanager
async def lifespan(_server: Server):
    cmd = _command()
    # Variables transmises au serveur stdio : tout l'environnement, sauf celles du pont.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GARNISON_")}
    params = StdioServerParameters(command=cmd[0], args=cmd[1:], env=env)
    # Délai large : au premier démarrage, `npx` télécharge le paquet du serveur MCP.
    timeout = float(os.environ.get("GARNISON_MCP_TIMEOUT", "120"))
    async with Client(params, read_timeout_seconds=timeout) as client:
        _upstream["client"] = client
        print(f"bridge ready: {' '.join(cmd)}", flush=True)
        yield {}


async def list_tools(_ctx, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
    cursor = params.cursor if params else None
    return await _upstream["client"].list_tools(cursor=cursor)


async def call_tool(_ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
    return await _upstream["client"].call_tool(params.name, params.arguments or {})


server = Server(
    "garnison-mcp-bridge", lifespan=lifespan, on_list_tools=list_tools, on_call_tool=call_tool
)


def main() -> None:
    hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "localhost:*").split(",") if h]
    app = server.streamable_http_app(
        streamable_http_path=os.environ.get("MCP_PATH", "/mcp"),
        json_response=True,
        stateless_http=True,
        host="0.0.0.0",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts
        ),
    )
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("MCP_PORT", "8000")))


if __name__ == "__main__":
    main()
