import json
from datetime import UTC, datetime

import pytest
from garnison_core import mcpgw, store
from garnison_core.db import ResourceRow, ToolCallRow, make_sessionmaker
from garnison_core.policies import effective
from garnison_core.validation import validate_text
from sqlalchemy import select


@pytest.fixture
def ctx(engine, make_client):
    admin = make_client()
    sessions = make_sessionmaker(engine)

    def apply(*docs):
        report = validate_text("---\n".join(docs))
        assert report.ok, [i.format() for i in report.issues]
        with sessions() as s:
            store.apply(s, report.resources)
            s.commit()

    def row(name):
        with sessions() as s:
            return s.scalars(select(ResourceRow).where(ResourceRow.name == name)).one()

    return admin, sessions, apply, row


TOOL = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: prometheus
spec:
  type: mcp
  transport: http
  url: http://mcp-prometheus:8000/mcp
  allowedAgents:
    selector: { team: homelab }
"""
AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: sentinelle
  labels: { team: homelab, env: prod }
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: cle
  prompt:
    text: go
  runtime:
    network: {network}
  tools:
    - ref: prometheus
      actions: [query, query_range, targets]
"""
SECRET = """\
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: cle
spec:
  source:
    env: K
"""


def policy(name, body, selector="{ env: prod }"):
    return f"""\
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: {name}
spec:
  selector: {selector}
{body}"""


def test_deny_removes_action_from_gateway_rules(ctx):
    admin, sessions, apply, row = ctx
    deny = "  tools:\n    deny:\n      - ref: prometheus\n        actions: [query_range]\n"
    apply(TOOL, SECRET, AGENT.replace("{network}", "restricted"), policy("sans-historique", deny))
    with sessions() as s:
        rules = mcpgw.build_config(s).config["mcp"]["policies"]["mcpAuthorization"]["rules"]
        eff = effective(s, row("sentinelle"))
    rule = [r for r in rules if '"sentinelle"' in r][0]
    assert '["query", "targets"]' in rule and "query_range" not in rule
    tools = eff["tools"][0]
    assert tools["allowed"] == ["query", "targets"]
    assert tools["denied"] == {"query_range": "policy sans-historique"}
    assert eff["policies"] == ["sans-historique"]


def test_deny_star_removes_whole_tool_and_policy_only_on_matching_labels(ctx):
    admin, sessions, apply, row = ctx
    deny = "  tools:\n    deny:\n      - ref: prometheus\n        actions: ['*']\n"
    apply(
        TOOL,
        SECRET,
        AGENT.replace("{network}", "restricted"),
        policy("rien", deny, "{ env: test }"),
    )
    with sessions() as s:
        assert effective(s, row("sentinelle"))["tools"][0]["allowed"] == [
            "query",
            "query_range",
            "targets",
        ]
    apply(policy("rien", deny))  # la policy vise maintenant env=prod
    with sessions() as s:
        assert effective(s, row("sentinelle"))["tools"][0]["allowed"] == []
        rules = mcpgw.build_config(s).config["mcp"]["policies"]["mcpAuthorization"]["rules"]
    assert not any('"sentinelle"' in r for r in rules)


def test_most_restrictive_model_and_network(ctx):
    admin, sessions, apply, row = ctx
    apply(
        TOOL,
        SECRET,
        AGENT.replace("{network}", "open"),
        policy("cloud-ok", "  models:\n    allow: [anthropic/*]\n"),
        policy("local", "  models:\n    allow: [ollama/*]\n  network: [none, restricted]\n"),
    )
    with sessions() as s:
        eff = effective(s, row("sentinelle"))
    assert "interdit par la policy `local`" in eff["model"]["refusal"]
    assert "Mode réseau `open` interdit par la policy `local`" in eff["network"]["refusal"]
    detail = admin.get("/v1/agents/sentinelle").json()["effective"]
    assert detail["network"]["refusal"] == eff["network"]["refusal"]


def test_reconciler_refuses_forbidden_network(ctx, engine):
    from garnison_core.reconciler import Reconciler

    admin, sessions, apply, row = ctx
    apply(
        SECRET,
        AGENT.replace("{network}", "open").replace(
            "  tools:\n    - ref: prometheus\n      actions: [query, query_range, targets]\n", ""
        ),
        policy("ferme", "  network: [restricted]\n"),
    )

    class NoDocker:
        def list(self):
            return []

        def create(self, spec):
            raise AssertionError("ne doit pas démarrer")

        def image_available(self, image):
            return True

    Reconciler(sessions, NoDocker()).reconcile_once()
    r = row("sentinelle")
    assert r.phase == "failed" and "interdit par la policy `ferme`" in r.phase_reason


# --- Journal de la passerelle MCP ---------------------------------------------------------

LINE_OK = {
    "level": "info",
    "time": "2026-11-22T11:51:26.222664Z",
    "http.status": 200,
    "jwt.sub": "sentinelle",
    "mcp.method.name": "tools/call",
    "mcp.target": "prometheus",
    "gen_ai.tool.name": "targets",
    "duration": "302ms",
    "garnison_run": "14",
}
LINE_DENIED = {
    "level": "error",
    "time": "2026-11-22T11:51:26.377822Z",
    "http.status": 400,
    "jwt.sub": "sentinelle",
    "mcp.method.name": "tools/call",
    "mcp.target": "gitea",
    "gen_ai.tool.name": "get_me",
    "error": "mcp: authorization denied for tool: gitea_get_me",
    "reason": "Authorization",
    "duration": "0ms",
    "garnison_run": "",
}


def test_parse_log_line():
    ok = mcpgw.parse_log_line(json.dumps(LINE_OK))
    assert ok["allowed"] and ok["run_id"] == 14 and ok["duration_ms"] == 302
    assert ok["ts"] == datetime(2026, 11, 22, 11, 51, 26, 222664, tzinfo=UTC)
    denied = mcpgw.parse_log_line(json.dumps(LINE_DENIED))
    assert (
        not denied["allowed"] and denied["reason"] == "Authorization" and denied["run_id"] is None
    )
    assert mcpgw.parse_log_line("pas du json") is None
    assert mcpgw.parse_log_line(json.dumps({**LINE_OK, "mcp.method.name": "tools/list"})) is None


def test_reconciler_ingests_gateway_log_once(ctx):
    from garnison_core.reconciler import Reconciler

    admin, sessions, apply, row = ctx

    class LogBackend:
        def __init__(self):
            self.lines = [json.dumps(LINE_OK), "texte non JSON", json.dumps(LINE_DENIED)]

        def list(self):
            return []

        def logs(self, container, since):
            assert container == "garnison-mcp-1"
            return list(self.lines)

    backend = LogBackend()
    rec = Reconciler(sessions, backend, mcp_container="garnison-mcp-1", schedule=False)
    rec.reconcile_once()
    rec.reconcile_once()  # mêmes lignes renvoyées : pas de doublon
    with sessions() as s:
        calls = list(s.scalars(select(ToolCallRow).order_by(ToolCallRow.ts)))
    assert [(c.tool, c.action, c.allowed) for c in calls] == [
        ("prometheus", "targets", True),
        ("gitea", "get_me", False),
    ]
    items = admin.get("/v1/tool-calls", params={"denied": "true"}).json()["items"]
    assert len(items) == 1 and items[0]["reason"] == "Authorization"
    assert admin.get("/v1/tool-calls", params={"run": 14}).json()["items"][0]["action"] == "targets"
