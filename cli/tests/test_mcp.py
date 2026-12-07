"""Étape 24 : Garnison comme serveur MCP."""

import asyncio

import pytest
from garnison_cli.client import GarnisonClient
from garnison_cli.config import Context
from garnison_cli.mcp_server import build_server
from mcp import Client

MANIFESTS = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata: {name: prometheus}
spec: {type: mcp, transport: http, url: "http://mcp-prometheus:8000/mcp"}
---
apiVersion: garnison.dev/v1
kind: Agent
metadata: {name: sentinelle}
spec:
  model: {provider: ollama, name: m}
  prompt: {text: Surveille.}
  tools:
    - {ref: prometheus, actions: [query, alerts]}
"""


@pytest.fixture
def api(make_client):
    admin = make_client()
    r = admin.post("/v1/apply", content=MANIFESTS, headers={"Content-Type": "application/yaml"})
    assert r.status_code == 200, r.text

    def server(allow=(), name="essai"):
        c = GarnisonClient(
            Context(name="t", url="http://test", token="t" * 32), http=make_client(token=None)
        )
        c.http.headers["X-Garnison-Actor"] = f"mcp:{name}"
        return build_server(c, set(allow))

    return admin, server


def call(srv, tool=None, **args):
    async def go():
        async with Client(srv) as client:
            if tool is None:
                return [t.name for t in (await client.list_tools()).tools]
            r = await client.call_tool(tool, args)
            return r.content[0].text, r.is_error

    return asyncio.run(go())


def test_read_only_by_default(api):
    admin, server = api
    srv = server()
    tools = call(srv)
    assert set(tools) == {
        "overview",
        "list_agents",
        "describe_agent",
        "list_runs",
        "get_run",
        "audit",
        "list_approvals",
    }
    text, err = call(srv, "list_agents")
    assert not err and "sentinelle | pending | risque A" in text
    text, err = call(srv, "describe_agent", name="sentinelle")
    assert "Risque : A" in text and "prometheus :" in text
    text, err = call(srv, "overview")
    assert "Agents : 0 en marche sur 1" in text


def test_pause_is_audited_as_mcp_actor(api):
    """Critère : « mets l'agent en pause » le met en pause et l'audit le montre."""
    admin, server = api
    srv = server({"pause", "resume"}, name="claude")
    assert {"pause_agent", "resume_agent"} <= set(call(srv)) and "approve" not in call(srv)
    text, err = call(srv, "pause_agent", name="sentinelle")
    assert not err and text == "Agent sentinelle mis en pause."
    assert admin.get("/v1/agents/sentinelle").json()["status"]["phase"] == "paused"
    events = admin.get("/v1/audit", params={"kind": "agent.pause"}).json()["items"]
    assert events[-1]["actor"] == "mcp:claude"
    text, _ = call(srv, "audit", kind="agent")
    assert "mcp:claude | agent.pause" in text


def test_errors_are_readable_and_actor_needs_admin_token(api, make_client):
    admin, server = api
    text, err = call(server({"pause"}), "pause_agent", name="absent")
    assert err and "introuvable" in text
    # sans le jeton admin, l'en-tête d'acteur n'a aucun effet (et la requête est refusée)
    anon = make_client(token=None)
    r = anon.post("/v1/agents/sentinelle/pause", headers={"X-Garnison-Actor": "mcp:pirate"})
    assert r.status_code == 401
    with pytest.raises(ValueError, match="actions inconnues"):
        server({"delete"})
