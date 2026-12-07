import json

import pytest
from garnison_core import mcpgw, store
from garnison_core import secrets_store as S
from garnison_core.db import make_sessionmaker
from garnison_core.validation import validate_text

VALUE = "cle-tres-secrete-0123456789"


def test_encrypt_roundtrip_and_aad(tmp_path):
    key = S.MasterKey.load_or_create(tmp_path / "master.key")
    assert oct((tmp_path / "master.key").stat().st_mode & 0o777) == "0o600"
    nonce, ct = key.encrypt("gitea-token", VALUE)
    assert VALUE.encode() not in ct
    assert key.decrypt("gitea-token", nonce, ct) == VALUE
    with pytest.raises(S.SecretError):
        key.decrypt("autre-nom", nonce, ct)  # valeur recopiée sous un autre nom
    other = S.MasterKey.load_or_create(tmp_path / "autre.key")
    with pytest.raises(S.SecretError):
        other.decrypt("gitea-token", nonce, ct)
    again = S.MasterKey.load_or_create(tmp_path / "master.key")
    assert again.key_id == key.key_id
    with pytest.raises(S.SecretError):
        S.MasterKey.load_or_create(tmp_path / "absente.key", create=False)


def test_mask():
    text = f"clé {VALUE} puis sk-ant-api03-abcdefghijklmnop et Bearer abcdefghijklmnopqrstuv"
    out = S.mask(text, [VALUE, "court"])
    assert VALUE not in out and "sk-ant-api03" not in out and "abcdefghijklmnopqrstuv" not in out
    assert out.count(S.MASK) == 3 and "Bearer ••••" in out
    assert S.mask(None, [VALUE]) is None


@pytest.fixture
def api(engine, make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("GARNISON_MASTER_KEY_FILE", str(tmp_path / "keys" / "master.key"))
    monkeypatch.setenv("GARNISON_MCP_SECRETS_DIR", str(tmp_path / "mcp-secrets"))
    client = make_client()
    return client, make_sessionmaker(engine), tmp_path


def test_create_rotate_list_delete(api):
    client, sessions, tmp = api
    tool = (
        "apiVersion: garnison.dev/v1\nkind: Tool\nmetadata:\n  name: gitea\nspec:\n"
        "  type: mcp\n  transport: http\n  url: http://g:8000/mcp\n  secretRef: gitea-token\n"
    )
    r = client.post("/v1/secrets/gitea-token/value", json={"value": VALUE, "mode": "create"})
    assert r.status_code == 200 and r.json() == {
        "name": "gitea-token",
        "version": 1,
        "rotatedAt": None,
    }
    assert VALUE not in r.text
    # pas encore référencé par un outil : non publié pour la passerelle MCP
    assert not (tmp / "mcp-secrets" / "gitea-token").exists()
    client.post("/v1/apply", content=tool, headers={"Content-Type": "application/yaml"})
    assert (tmp / "mcp-secrets" / "gitea-token").read_text() == VALUE
    # la ressource Secret est créée avec la source store
    detail = client.get("/v1/secrets/gitea-token").json()
    assert detail["manifest"]["spec"]["source"]["store"] is True
    assert detail["value"]["version"] == 1 and VALUE not in json.dumps(detail)
    assert (
        client.post(
            "/v1/secrets/gitea-token/value", json={"value": "x" * 8, "mode": "create"}
        ).status_code
        == 409
    )
    r = client.post(
        "/v1/secrets/gitea-token/value", json={"value": "nouvelle-valeur-42", "mode": "rotate"}
    )
    assert r.json()["version"] == 2 and r.json()["rotatedAt"]
    assert (tmp / "mcp-secrets" / "gitea-token").read_text() == "nouvelle-valeur-42"
    assert client.post(
        "/v1/secrets/absent/value", json={"value": "abcdefgh", "mode": "rotate"}
    ).status_code in (404, 422)
    listed = client.get("/v1/secrets").json()["items"]
    assert listed[0]["source"] == "store" and listed[0]["value"]["version"] == 2
    assert "nouvelle-valeur-42" not in json.dumps(listed)
    with sessions() as s:
        raw = s.execute(
            __import__("sqlalchemy").text("SELECT ciphertext FROM secret_values")
        ).scalar()
    assert b"nouvelle-valeur-42" not in bytes(raw)
    assert client.delete("/v1/secrets/gitea-token").status_code == 200
    assert not (tmp / "mcp-secrets" / "gitea-token").exists()


def test_env_secret_cannot_get_store_value(api):
    client, sessions, _ = api
    report = validate_text(
        "apiVersion: garnison.dev/v1\nkind: Secret\nmetadata:\n  name: ancienne\n"
        "spec:\n  source:\n    env: X\n"
    )
    with sessions() as s:
        store.apply(s, report.resources)
        s.commit()
    r = client.post("/v1/secrets/ancienne/value", json={"value": "abcdefgh"})
    assert r.status_code == 409 and r.json()["error"] == "not_store"


def test_runs_mask_secret_values(api):
    from garnison_core import runs as R

    client, sessions, _ = api
    client.post("/v1/secrets/cle/value", json={"value": VALUE, "mode": "create"})
    agent = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: bavard
spec:
  model:
    provider: ollama
    name: m
  prompt:
    text: go
"""
    client.post("/v1/apply", content=agent, headers={"Content-Type": "application/yaml"})
    run = client.post("/v1/agents/bavard/runs").json()
    with sessions() as s:
        tok = R.issue_agent_token(s, "bavard")
        s.commit()
    from fastapi.testclient import TestClient

    ag = TestClient(client.app)
    ag.headers["Authorization"] = f"Bearer {tok}"
    ag.post("/v1/agent/runs/next")
    ag.post(
        f"/v1/agent/runs/{run['id']}/events",
        json={"events": [{"type": "x", "message": f"j'ai vu {VALUE}"}]},
    )
    ag.post(
        f"/v1/agent/runs/{run['id']}/finish",
        json={"status": "succeeded", "output": f"clé = {VALUE}, sk-ant-api03-zzzzzzzzzzzz"},
    )
    page = client.get(f"/v1/runs/{run['id']}/events").json()
    assert VALUE not in json.dumps(page)
    assert page["items"][0]["message"] == f"j'ai vu {S.MASK}"
    assert "sk-ant" not in page["run"]["output"]


def test_gateway_config_uses_secret_file_only_when_value_exists(api):
    client, sessions, _ = api
    tool = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: gitea
spec:
  type: mcp
  transport: http
  url: http://gitea-mcp:8000/mcp
  secretRef: gitea-token
"""
    secret = (
        "apiVersion: garnison.dev/v1\nkind: Secret\nmetadata:\n  name: gitea-token\n"
        "spec:\n  source:\n    store: true\n"
    )
    report = validate_text(tool + "---\n" + secret)
    with sessions() as s:
        store.apply(s, report.resources)
        s.commit()
        cfg = mcpgw.build_config(s)
    assert cfg.config["mcp"]["targets"] == [] and "sans valeur" in cfg.skipped[0]
    client.post("/v1/secrets/gitea-token/value", json={"value": VALUE})
    with sessions() as s:
        target = mcpgw.build_config(s).config["mcp"]["targets"][0]
    assert target["policies"] == {"backendAuth": {"key": {"file": "/secrets/gitea-token"}}}


def test_model_gateway_decrypts_store_secret(api, monkeypatch):
    import httpx2 as httpx
    from fastapi.testclient import TestClient
    from garnison_core import runs as R
    from garnison_core.gateway import create_gateway

    client, sessions, _ = api
    client.post("/v1/secrets/anthropic-key/value", json={"value": VALUE, "mode": "create"})
    agent = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: anthropic-key
  prompt:
    text: go
"""
    client.post("/v1/apply", content=agent, headers={"Content-Type": "application/yaml"})
    seen = []

    def upstream(request):
        seen.append(request.headers["x-api-key"])
        return httpx.Response(
            200, json={"content": [], "usage": {"input_tokens": 1, "output_tokens": 1}}
        )

    gw = TestClient(
        create_gateway(
            "",
            engine=sessions.kw["bind"],
            http=httpx.AsyncClient(transport=httpx.MockTransport(upstream)),
            anthropic_upstream="https://a.test",
            accept_agent_token=True,
        )
    )
    with sessions() as s:
        tok = R.issue_agent_token(s, "veille")
        s.commit()
    body = json.dumps({"model": "claude-haiku-5-5", "max_tokens": 5, "messages": []})
    assert (
        gw.post("/anthropic/v1/messages", content=body, headers={"x-api-key": tok}).status_code
        == 200
    )
    assert seen == [VALUE]


def test_model_key_is_not_published_to_mcp_gateway(api):
    client, sessions, tmp = api
    client.post("/v1/secrets/anthropic-key/value", json={"value": VALUE, "mode": "create"})
    assert not (tmp / "mcp-secrets" / "anthropic-key").exists()
