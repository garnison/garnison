import json

import jwt
import pytest
import yaml
from garnison_core import mcpgw, store
from garnison_core.db import make_sessionmaker
from garnison_core.validation import validate_text


@pytest.fixture
def sessions(engine, make_client):
    make_client()  # vide les tables
    return make_sessionmaker(engine)


def apply(sessions, *docs):
    report = validate_text("---\n".join(docs))
    assert report.ok, [i.format() for i in report.issues]
    with sessions() as s:
        store.apply(s, report.resources)
        s.commit()


def tool(name, extra="", selector="{ team: homelab }"):
    return f"""\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: {name}
spec:
  type: mcp
  transport: http
  url: http://{name}:8000/mcp
{extra}  allowedAgents:
    selector: {selector}
"""


def agent(name, grants, team="homelab"):
    tools = "".join(f"    - ref: {r}\n      actions: {json.dumps(a)}\n" for r, a in grants)
    return f"""\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: {name}
  labels: {{ team: {team} }}
spec:
  model:
    provider: ollama
    name: m
  prompt:
    text: go
  tools:
{tools}"""


SECRET = """\
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: gitea-token
spec:
  source:
    env: GITEA_TOKEN
"""


def rules_of(cfg):
    return cfg.config["mcp"]["policies"]["mcpAuthorization"]["rules"]


def test_empty_config_denies_everything(sessions):
    with sessions() as s:
        cfg = mcpgw.build_config(s)
    assert cfg.config["mcp"]["targets"] == []
    rules = rules_of(cfg)
    assert rules[0] == "false"  # une liste vide autoriserait tout dans agentgateway
    assert rules[1] == 'jwt.sub == "garnison-catalog" && mcp.methodName == "tools/list"'
    assert cfg.config["mcp"]["prefixMode"] == "always"
    assert cfg.config["mcp"]["policies"]["jwtAuth"]["mode"] == "strict"


def test_rules_per_agent_and_action(sessions):
    apply(
        sessions,
        tool("prometheus"),
        tool("gitea", "  secretRef: gitea-token\n"),
        SECRET,
        agent(
            "sentinelle", [("prometheus", ["query", "alerts", "query"]), ("gitea", ["repo_read"])]
        ),
        agent("intrus", [("prometheus", ["query"])], team="autre"),  # hors du sélecteur
        agent("fantome", [("absent", ["x"])]),  # outil inexistant
    )
    with sessions() as s:
        cfg = mcpgw.build_config(s, jwks_path="/cfg/jwks.json")
    rules = rules_of(cfg)
    assert (
        'jwt.sub == "sentinelle" && mcp.tool.target == "prometheus" '
        '&& mcp.tool.name in ["alerts", "query"]' in rules
    )
    assert (
        'jwt.sub == "sentinelle" && mcp.tool.target == "gitea" && mcp.tool.name in ["repo_read"]'
        in rules
    )
    assert not any("intrus" in r or "fantome" in r for r in rules)
    targets = {t["name"]: t for t in cfg.config["mcp"]["targets"]}
    assert targets["gitea"]["policies"] == {"backendAuth": {"key": "$GITEA_TOKEN"}}
    assert "policies" not in targets["prometheus"]
    rendered = cfg.render()
    assert rendered.startswith("# Généré par le réconciliateur Garnison")
    assert yaml.safe_load(rendered) == cfg.config


def test_tool_with_missing_secret_is_not_published(sessions):
    apply(sessions, tool("gitea", "  secretRef: absent\n"), agent("a", [("gitea", ["repo_read"])]))
    with sessions() as s:
        cfg = mcpgw.build_config(s)
    assert cfg.config["mcp"]["targets"] == []
    assert cfg.skipped and "absent" in cfg.skipped[0]
    assert not any('"a"' in r for r in rules_of(cfg))


def test_signer_tokens_verify_with_jwks(tmp_path):
    signer = mcpgw.Signer.load_or_create(tmp_path / "keys" / "agent.pem")
    assert oct((tmp_path / "keys" / "agent.pem").stat().st_mode & 0o777) == "0o600"
    again = mcpgw.Signer.load_or_create(tmp_path / "keys" / "agent.pem")
    assert again.kid == signer.kid  # même clé au redémarrage
    signer.write_jwks(tmp_path / "jwks.json")
    jwks = json.loads((tmp_path / "jwks.json").read_text())
    key = jwt.PyJWK(jwks["keys"][0]).key
    claims = jwt.decode(
        signer.token("sentinelle"), key, algorithms=["ES256"], audience="garnison-mcp"
    )
    assert claims["sub"] == "sentinelle" and claims["iss"] == "garnison"
    assert claims["exp"] - claims["iat"] == mcpgw.TOKEN_TTL_S


def test_tool_url():
    from garnison_core.db import ResourceRow

    def row(spec):
        return ResourceRow(kind="Tool", name="t", manifest={"spec": spec})

    assert mcpgw.tool_url(row({"transport": "http", "url": "http://x/mcp"})) == "http://x/mcp"
    assert (
        mcpgw.tool_url(row({"transport": "stdio", "command": ["x"]}))
        == "http://garnison-tool-t:8000/mcp"
    )
    assert (
        mcpgw.tool_url(row({"transport": "http", "image": "i", "port": 9000, "path": "/m"}))
        == "http://garnison-tool-t:9000/m"
    )


def test_mcp_token_and_catalog_endpoints(engine, make_client, monkeypatch, tmp_path):
    from garnison_core import runs as R

    monkeypatch.setenv("GARNISON_SIGNING_KEY_FILE", str(tmp_path / "k.pem"))
    monkeypatch.setenv("GARNISON_MCP_JWKS_FILE", str(tmp_path / "cfg" / "jwks.json"))
    monkeypatch.setenv("GARNISON_AGENT_MCP_URL", "http://garnison-mcp:3000/mcp")
    admin = make_client()
    sessions = make_sessionmaker(engine)
    apply(sessions, tool("prometheus"), agent("sentinelle", [("prometheus", ["query"])]))
    assert (tmp_path / "cfg" / "jwks.json").exists()
    with sessions() as s:
        tok = R.issue_agent_token(s, "sentinelle")
        s.commit()
    ag = make_client(token=None)
    ag.headers["Authorization"] = f"Bearer {tok}"
    body = ag.post("/v1/agent/mcp-token").json()
    assert body["url"] == "http://garnison-mcp:3000/mcp" and body["expiresIn"] == 3600
    assert jwt.decode(body["token"], options={"verify_signature": False})["sub"] == "sentinelle"
    assert admin.post("/v1/agent/mcp-token").status_code == 401  # l'admin n'est pas un agent

    seen = {}

    async def fake_list(url, token):
        seen["sub"] = jwt.decode(token, options={"verify_signature": False})["sub"]
        return [
            {"name": "prometheus_query", "description": "PromQL"},
            {"name": "gitea_repo_read", "description": "autre outil"},
        ]

    admin.app.state.mcp_list_tools = fake_list
    cat = admin.get("/v1/tools/prometheus/catalog").json()
    assert seen["sub"] == "garnison-catalog"
    assert cat["actions"] == [{"name": "query", "description": "PromQL"}]
    assert cat["access"] == [
        {"agent": "sentinelle", "actions": ["query"], "denied": {}, "allowed": True, "reason": None}
    ]
    assert admin.get("/v1/tools/absent/catalog").status_code == 404


def test_mcp_disabled_without_key(engine, make_client, monkeypatch):
    monkeypatch.delenv("GARNISON_SIGNING_KEY_FILE", raising=False)
    from garnison_core import runs as R

    make_client()
    sessions = make_sessionmaker(engine)
    apply(sessions, agent("a", []).replace("  tools:\n", ""))
    with sessions() as s:
        tok = R.issue_agent_token(s, "a")
        s.commit()
    ag = make_client(token=None)
    ag.headers["Authorization"] = f"Bearer {tok}"
    r = ag.post("/v1/agent/mcp-token")
    assert r.status_code == 503 and r.json()["error"] == "mcp_disabled"
