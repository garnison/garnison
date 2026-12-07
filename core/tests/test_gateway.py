import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from garnison_core import runs as R
from garnison_core import store
from garnison_core.budget import next_midnight, resume_due
from garnison_core.db import ModelUsageRow, ResourceRow, make_sessionmaker
from garnison_core.gateway import create_gateway
from garnison_core.validation import validate_text
from sqlalchemy import func, select

SECRET = """\
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: cle
spec:
  source:
    env: ANTHROPIC_API_KEY
"""
AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: {name}
  labels: {{ env: {env} }}
spec:
  model:
    provider: {provider}
    name: {model}
{extra}  prompt:
    text: go
{limits}"""


def agent_yaml(name="veille", provider="anthropic", model="claude-haiku-5-5", cap=None, env="test"):
    extra = (
        "    secretRef: cle\n"
        if provider == "anthropic"
        else "    baseUrl: http://ollama-local:11434\n"
    )
    limits = f"  limits:\n    maxCostPerDay: {cap}\n" if cap else ""
    return AGENT.format(
        name=name, provider=provider, model=model, extra=extra, limits=limits, env=env
    )


def anthropic_reply(inp=1000, out=200):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": "RAS"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": inp, "output_tokens": out},
    }


class Upstream:
    def __init__(self):
        self.requests = []
        self.reply = anthropic_reply()
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        # Réponses par hôte (secours) : {hôte: (statut, corps)} ou une exception à lever.
        route = getattr(self, "by_host", {}).get(request.url.host)
        if isinstance(route, Exception):
            raise route
        if route is not None:
            return httpx.Response(route[0], json=route[1])
        return httpx.Response(self.status, json=self.reply, headers={"request-id": "req_upstream"})


@pytest.fixture
def gw(engine, monkeypatch, make_client):
    make_client()  # vide les tables
    monkeypatch.setenv("GARNISON_USD_EUR", "1")
    sessions = make_sessionmaker(engine)
    up = Upstream()
    http = httpx.AsyncClient(transport=httpx.MockTransport(up))
    app = create_gateway(
        "",
        engine=engine,
        http=http,
        environ={"ANTHROPIC_API_KEY": "cle-amont-factice"},
        accept_agent_token=True,
        anthropic_upstream="https://anthropic.test",
    )
    client = TestClient(app)

    def apply(*docs):
        report = validate_text("---\n".join(docs))
        assert report.ok, [i.format() for i in report.issues]
        with sessions() as s:
            store.apply(s, report.resources)
            s.commit()

    def token(name="veille"):
        with sessions() as s:
            t = R.issue_agent_token(s, name)
            s.commit()
        return t

    def call(tok, model="claude-haiku-5-5", run=None, path="/anthropic/v1/messages", **body):
        headers = {"x-api-key": tok, "anthropic-version": "2023-06-01"}
        if run is not None:
            headers["x-garnison-run"] = str(run)
        payload = {
            "model": model,
            "max_tokens": 100,
            "messages": [{"role": "user", "content": "go"}],
            **body,
        }
        return client.post(path, content=json.dumps(payload), headers=headers)

    def agent(name="veille"):
        with sessions() as s:
            return s.scalars(select(ResourceRow).where(ResourceRow.name == name)).one()

    client.app_ref = app
    return client, up, apply, token, call, agent, sessions


def test_forwards_with_real_key_and_records_cost(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, agent_yaml())
    tok = token()
    r = call(tok)
    assert r.status_code == 200 and r.json()["content"][0]["text"] == "RAS"
    assert r.headers["request-id"] == "req_upstream"
    sent = up.requests[0]
    assert str(sent.url) == "https://anthropic.test/v1/messages"
    assert sent.headers["x-api-key"] == "cle-amont-factice"  # la vraie clé, côté passerelle
    assert tok not in str(sent.headers)  # le jeton de l'agent ne sort jamais
    with sessions() as s:
        row = s.scalars(select(ModelUsageRow)).one()
    # 1000 × 0,10 $ + 200 × 0,50 $ par million = 0,0002 $ (taux 1)
    assert (row.agent, row.input_tokens, row.output_tokens) == ("veille", 1000, 200)
    assert row.cost_eur == Decimal("0.000200")


def test_run_cost_is_accumulated(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, agent_yaml())
    tok = token()
    with sessions() as s:
        run = R.create_run(s, "veille", "manual")
        s.commit()
        rid = run.id
    with sessions() as s:
        R.claim_next(s, "veille")
        s.commit()
    call(tok, run=rid)
    call(tok, run=rid)
    with sessions() as s:
        assert R.get_run(s, rid).cost_eur == Decimal("0.000400")


@pytest.mark.parametrize(
    ("tok", "model", "status", "kind"),
    [
        ("gsa.veille.faux", "claude-haiku-5-5", 401, "authentication_error"),
        (None, "claude-opus-5-5", 403, "permission_error"),
    ],
)
def test_auth_and_model_enforcement(gw, tok, model, status, kind):
    client, up, apply, token, call, *_ = gw
    apply(SECRET, agent_yaml())
    r = call(tok or token(), model=model)
    assert r.status_code == status
    assert r.json()["error"]["type"] == kind
    assert up.requests == []


def test_streaming_refused_and_missing_key(gw, engine):
    client, up, apply, token, call, *_ = gw
    apply(SECRET, agent_yaml())
    tok = token()
    assert call(tok, stream=True).status_code == 400
    bare = TestClient(create_gateway("", engine=engine, environ={}, accept_agent_token=True))
    r = bare.post(
        "/anthropic/v1/messages",
        content=json.dumps({"model": "claude-haiku-5-5", "messages": []}),
        headers={"x-api-key": tok},
    )
    assert r.status_code == 502 and "absente côté passerelle" in r.json()["error"]["message"]


def test_budget_pauses_agent_and_blocks_next_call(gw):
    client, up, apply, token, call, agent, sessions = gw
    # Plafond 0,0003 € : 1er appel (0,0002 €) accepté, 2e accepté mais dépasse, 3e refusé.
    apply(SECRET, agent_yaml(cap="0.0003 EUR"))
    tok = token()
    assert call(tok).status_code == 200
    assert agent().phase != "paused"
    assert call(tok).status_code == 200  # dépassement d'un appel au plus
    a = agent()
    assert a.phase == "paused" and "Budget du jour atteint" in a.phase_reason
    assert a.paused_until == next_midnight()
    r = call(tok)
    assert r.status_code == 402 and r.json()["error"]["type"] == "budget_exceeded"
    assert len(up.requests) == 2


def test_default_cap_and_policy_cap(gw, monkeypatch):
    client, up, apply, token, call, agent, sessions = gw
    monkeypatch.setenv("GARNISON_DEFAULT_MAX_COST_PER_DAY", "0.0001 EUR")
    policy = """\
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: plafond-prod
spec:
  selector: { env: prod }
  limits:
    maxCostPerDay: 0.0001 EUR
"""
    apply(SECRET, policy, agent_yaml("sans-budget"), agent_yaml("prod", cap="5 EUR", env="prod"))
    from garnison_core.budget import daily_cap

    with sessions() as s:
        assert daily_cap(s, agent("sans-budget")) == (Decimal("0.0001"), "défaut")
        assert daily_cap(s, agent("prod")) == (Decimal("0.0001"), "policy plafond-prod")
    call(token("prod"))
    assert agent("prod").phase == "paused"


def test_ollama_route_is_free(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(agent_yaml("local", provider="ollama", model="qwen3.5:4b"))
    up.reply = {
        "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 500, "completion_tokens": 50},
    }
    r = call(token("local"), model="qwen3.5:4b", path="/openai/v1/chat/completions")
    assert r.status_code == 200
    assert str(up.requests[0].url) == "http://ollama-local:11434/v1/chat/completions"
    assert "authorization" not in up.requests[0].headers
    with sessions() as s:
        assert s.scalar(select(func.sum(ModelUsageRow.cost_eur))) == 0
    # un agent Ollama ne peut pas utiliser la route Anthropic
    assert call(token("local"), model="qwen3.5:4b").status_code == 403


def test_upstream_error_passes_through_without_cost(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, agent_yaml())
    up.status, up.reply = (
        400,
        {
            "type": "error",
            "error": {"type": "invalid_request_error", "message": "crédit insuffisant"},
        },
    )
    r = call(token())
    assert r.status_code == 400 and r.json()["error"]["message"] == "crédit insuffisant"
    with sessions() as s:
        assert s.scalar(select(func.count()).select_from(ModelUsageRow)) == 0


def test_resume_due_at_midnight():
    row = ResourceRow(name="x", kind="Agent", manifest={}, phase="paused")
    now = datetime(2026, 11, 21, 22, 0, tzinfo=UTC)
    row.paused_until = now + timedelta(hours=1)
    assert not resume_due(row, now)
    assert resume_due(row, now + timedelta(hours=2))
    assert row.phase == "pending" and row.paused_until is None
    manual = ResourceRow(name="y", kind="Agent", manifest={}, phase="paused", paused_until=None)
    assert not resume_due(manual, now + timedelta(days=3))  # pause manuelle : pas de reprise auto


# --- Jeton court et policies (étape 9) ---------------------------------------------------


def test_short_jwt_accepted_long_token_refused(engine, make_client, tmp_path):
    from garnison_core import mcpgw

    make_client()
    signer = mcpgw.Signer.load_or_create(tmp_path / "k.pem")
    signer.write_jwks(tmp_path / "jwks.json")
    up = Upstream()
    app = create_gateway(
        "",
        engine=engine,
        http=httpx.AsyncClient(transport=httpx.MockTransport(up)),
        environ={"ANTHROPIC_API_KEY": "cle-amont-factice"},
        anthropic_upstream="https://anthropic.test",
        jwks_path=str(tmp_path / "jwks.json"),
    )
    client = TestClient(app)
    sessions = make_sessionmaker(engine)
    report = validate_text(SECRET + "---\n" + agent_yaml())
    with sessions() as s:
        store.apply(s, report.resources)
        long_token = R.issue_agent_token(s, "veille")
        s.commit()

    def call(tok):
        body = {"model": "claude-haiku-5-5", "max_tokens": 10, "messages": []}
        return client.post(
            "/anthropic/v1/messages", content=json.dumps(body), headers={"x-api-key": tok}
        )

    models_jwt = signer.token("veille", audience=mcpgw.MODELS_AUDIENCE)
    assert call(models_jwt).status_code == 200
    assert call(signer.token("veille")).status_code == 401  # JWT destiné à la passerelle MCP
    assert call(long_token).status_code == 401  # jeton durable : plus accepté pour les modèles
    expired = signer.token("veille", ttl=-10, audience=mcpgw.MODELS_AUDIENCE)
    assert call(expired).status_code == 401
    other = mcpgw.Signer.load_or_create(tmp_path / "autre.pem")
    assert call(other.token("veille", audience=mcpgw.MODELS_AUDIENCE)).status_code == 401
    assert len(up.requests) == 1


def test_model_policy_refuses(gw):
    client, up, apply, token, call, agent, sessions = gw
    policy = """\
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: modeles-locaux
spec:
  selector: { env: test }
  models:
    allow: [ollama/*]
"""
    apply(SECRET, policy, agent_yaml())
    r = call(token())
    assert r.status_code == 403
    assert "interdit par la policy `modeles-locaux`" in r.json()["error"]["message"]
    assert up.requests == []


# --- Secours (étape 29) ------------------------------------------------------------------

FALLBACK_AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: cle
    fallback:
      - provider: ollama
        name: qwen2.5:3b
        baseUrl: http://ollama-local:11434
  prompt:
    text: go
{limits}"""

OLLAMA_REPLY = {
    "id": "chatcmpl-1",
    "choices": [
        {
            "message": {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "prometheus_query", "arguments": '{"q": "up"}'},
                    }
                ],
            },
            "finish_reason": "tool_calls",
        }
    ],
    "usage": {"prompt_tokens": 50, "completion_tokens": 7},
}


def audit_kinds(sessions, kind):
    from garnison_core.db import AuditEventRow

    with sessions() as s:
        return list(s.scalars(select(AuditEventRow).where(AuditEventRow.kind == kind)))


def test_fallback_on_revoked_key_translates_both_ways(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, FALLBACK_AGENT.format(limits=""))
    up.status, up.reply = 401, {"type": "error", "error": {"type": "authentication_error"}}
    up.by_host = {"ollama-local": (200, OLLAMA_REPLY)}
    tok = token()
    call_block = {
        "type": "tool_use",
        "id": "toolu_1",
        "name": "prometheus_query",
        "input": {"q": "x"},
    }
    result_block = {"type": "tool_result", "tool_use_id": "toolu_1", "content": "1"}
    history = [
        {"role": "user", "content": "état ?"},
        {"role": "assistant", "content": [call_block]},
        {"role": "user", "content": [result_block]},
    ]
    tools = [
        {"name": "prometheus_query", "description": "PromQL", "input_schema": {"type": "object"}}
    ]
    r = call(tok, messages=history, tools=tools, system="Tu surveilles.")
    assert r.status_code == 200, r.text
    # Réponse remise au format Anthropic, appel d'outil compris.
    out = r.json()
    assert out["stop_reason"] == "tool_use"
    assert out["content"][0] == {
        "type": "tool_use",
        "id": "call_1",
        "name": "prometheus_query",
        "input": {"q": "up"},
    }
    # Requête traduite en OpenAI, tout l'historique compris.
    sent = json.loads(up.requests[-1].content)
    assert str(up.requests[-1].url) == "http://ollama-local:11434/v1/chat/completions"
    assert sent["model"] == "qwen2.5:3b"
    assert [m["role"] for m in sent["messages"]] == ["system", "user", "assistant", "tool"]
    assert sent["messages"][2]["tool_calls"][0]["function"]["name"] == "prometheus_query"
    assert sent["messages"][3] == {"role": "tool", "tool_call_id": "toolu_1", "content": "1"}
    assert sent["tools"][0]["function"]["parameters"] == {"type": "object"}
    (ev,) = audit_kinds(sessions, "model.fallback")
    assert ev.target == "anthropic/claude-haiku-5-5 → ollama/qwen2.5:3b"
    assert ev.details["reason"] == "HTTP 401"
    with sessions() as s:
        row = s.scalars(select(ModelUsageRow)).one()
    assert (row.provider, row.model, row.cost_eur) == ("ollama", "qwen2.5:3b", Decimal("0"))

    # Collant : l'appel suivant va directement au secours, sans nouvel événement.
    n = len(up.requests)
    assert call(tok).status_code == 200
    assert len(up.requests) == n + 1 and up.requests[-1].url.host == "ollama-local"
    assert len(audit_kinds(sessions, "model.fallback")) == 1

    # Délai écoulé et principal rétabli : retour automatique, noté dans l'audit.
    for st in client.app_ref.state.fallback_state.values():
        st["until"] = 0
    up.status, up.reply = 200, anthropic_reply()
    r = call(tok)
    assert r.status_code == 200 and up.requests[-1].url.host == "anthropic.test"
    (back,) = audit_kinds(sessions, "model.recovered")
    assert back.details["from"] == "ollama/qwen2.5:3b"


def test_fallback_on_unreachable_and_not_on_bad_request(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, FALLBACK_AGENT.format(limits=""))
    tok = token()
    up.status, up.reply = 400, {"type": "error", "error": {"type": "invalid_request_error"}}
    up.by_host = {"ollama-local": (200, OLLAMA_REPLY)}
    assert call(tok).status_code == 400  # requête invalide : la bascule n'y changerait rien
    assert not audit_kinds(sessions, "model.fallback")
    up.by_host["anthropic.test"] = httpx.ConnectError("coupé")
    assert call(tok).status_code == 200
    assert audit_kinds(sessions, "model.fallback")[0].details["reason"].startswith("injoignable")


def test_budget_reached_switches_to_free_fallback_instead_of_pausing(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, FALLBACK_AGENT.format(limits="  limits:\n    maxCostPerDay: 0.0001 EUR\n"))
    up.by_host = {"ollama-local": (200, OLLAMA_REPLY)}
    tok = token()
    assert call(tok).status_code == 200  # 0,0002 € : plafond franchi, mais secours gratuit
    assert agent().phase != "paused"
    r = call(tok)
    assert r.status_code == 200 and up.requests[-1].url.host == "ollama-local"
    (ev,) = audit_kinds(sessions, "model.fallback")
    assert ev.details["reason"] == "budget"
    assert agent().phase != "paused"


def test_without_fallback_budget_still_pauses(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, agent_yaml(cap="0.0001 EUR"))
    tok = token()
    call(tok)
    assert agent().phase == "paused"


def test_model_override_translates_and_run_override_wins(gw):
    client, up, apply, token, call, agent, sessions = gw
    apply(SECRET, agent_yaml())
    up.by_host = {"ollama-local": (200, OLLAMA_REPLY), "autre": (200, OLLAMA_REPLY)}
    with sessions() as s:
        row = s.get(ResourceRow, agent().id)
        row.model_override = {
            "provider": "ollama",
            "name": "qwen2.5:3b",
            "baseUrl": "http://ollama-local:11434",
        }
        s.commit()
    tok = token()
    # Le runtime parle toujours Anthropic avec son modèle déclaré ; la passerelle traduit.
    r = call(tok)
    assert r.status_code == 200 and r.json()["stop_reason"] == "tool_use"
    assert up.requests[-1].url.host == "ollama-local"
    assert json.loads(up.requests[-1].content)["model"] == "qwen2.5:3b"
    # Un run avec son propre modèle (conversation, banc d'essai) passe avant celui de l'agent.
    with sessions() as s:
        run = R.create_run(s, "veille", "manual")
        run.model_override = {
            "provider": "ollama",
            "name": "llama3.2:3b",
            "baseUrl": "http://autre:11434",
        }
        s.commit()
        rid = run.id
    with sessions() as s:
        R.claim_next(s, "veille")
        s.commit()
    call(tok, run=rid)
    assert up.requests[-1].url.host == "autre"
    with sessions() as s:
        models = sorted(m for (m,) in s.execute(select(ModelUsageRow.model)))
    assert models == ["llama3.2:3b", "qwen2.5:3b"]
