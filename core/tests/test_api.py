import json
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
YAML = {"Content-Type": "application/yaml"}

AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
  labels: { team: homelab }
spec:
  model:
    provider: ollama
    name: qwen3:8b
  prompt:
    text: Fais la veille.
"""


def apply(client, body, **params):
    return client.post("/v1/apply", content=body, headers=YAML, params=params)


def test_healthz_needs_no_token(make_client):
    r = make_client(token=None).get("/healthz")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


@pytest.mark.parametrize("token", [None, "mauvais-jeton-mauvais-jeton-xx"])
def test_auth_required(make_client, token):
    c = make_client(token=token)
    for r in (c.get("/v1/agents"), c.post("/v1/apply", content=AGENT, headers=YAML)):
        assert r.status_code == 401
        assert r.json()["error"] == "unauthorized"
        assert r.headers["www-authenticate"] == "Bearer"


def test_apply_create_unchanged_configured(client):
    r = apply(client, AGENT)
    assert r.status_code == 200, r.text
    assert r.json()["results"] == [
        {"kind": "Agent", "name": "veille", "action": "created", "generation": 1}
    ]
    assert apply(client, AGENT).json()["results"][0]["action"] == "unchanged"
    changed = AGENT.replace("Fais la veille.", "Fais la veille, en bref.")
    res = apply(client, changed).json()["results"][0]
    assert res == {"kind": "Agent", "name": "veille", "action": "configured", "generation": 2}


def test_new_agent_is_pending(client):
    apply(client, AGENT)
    items = client.get("/v1/agents").json()["items"]
    assert len(items) == 1
    agent = items[0]
    assert agent["status"]["phase"] == "pending"
    assert agent["model"] == "ollama/qwen3:8b"
    assert agent["labels"] == {"team": "homelab"}


def test_get_returns_normalized_manifest(client):
    apply(client, AGENT)
    r = client.get("/v1/agents/veille")
    assert r.status_code == 200
    manifest = r.json()["manifest"]
    assert manifest["spec"]["runtime"]["network"] == "restricted"
    assert manifest["spec"]["runtime"]["memory"] == "512Mi"


def test_invalid_manifest_is_rejected_and_nothing_applied(client):
    body = (
        AGENT
        + "---\n"
        + AGENT.replace("name: veille", "name: autre").replace(
            "provider: ollama", "provider: olama"
        )
    )
    r = apply(client, body)
    assert r.status_code == 422
    data = r.json()
    assert data["error"] == "invalid"
    issue = data["issues"][0]
    assert issue["path"] == "spec.model.provider"
    assert issue["line"] == 20
    assert "`ollama`" in issue["hint"]
    assert client.get("/v1/agents").json()["items"] == []


def test_prompt_file_refused_by_api(client):
    r = apply(client, AGENT.replace("text: Fais la veille.", "file: ./p.md"))
    assert r.status_code == 422
    assert "fichier de prompt local" in r.json()["issues"][0]["message"]


def test_dry_run_persists_nothing(client):
    r = apply(client, AGENT, dryRun="true")
    assert r.status_code == 200
    assert r.json()["dryRun"] is True
    assert r.json()["results"][0]["action"] == "created"
    assert client.get("/v1/agents").json()["items"] == []


def test_json_body_single_list_and_items(client):
    import yaml

    obj = yaml.safe_load(AGENT)
    other = json.loads(json.dumps(obj))
    other["metadata"]["name"] = "veille-2"
    assert client.post("/v1/apply", json=obj).status_code == 200
    r = client.post("/v1/apply", json={"items": [obj, other]})
    assert [x["action"] for x in r.json()["results"]] == ["unchanged", "created"]
    bad = client.post(
        "/v1/apply", content="{pas du json", headers={"Content-Type": "application/json"}
    )
    assert bad.status_code == 400 and bad.json()["error"] == "bad_json"


def test_unsupported_media_type(client):
    r = client.post("/v1/apply", content="x", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415


def test_example_02_after_inlining_prompts(client):
    text = (EXAMPLES / "02-support-triage.yaml").read_text()
    prompt = (EXAMPLES / "prompts" / "triage.md").read_text().strip().replace("\n", " ")
    text = text.replace("file: ./prompts/triage.md", f"text: {json.dumps(prompt)}")
    r = apply(client, text)
    assert r.status_code == 200, r.text
    actions = {(x["kind"], x["name"]): x["action"] for x in r.json()["results"]}
    assert len(actions) == 5 and set(actions.values()) == {"created"}
    assert [t["name"] for t in client.get("/v1/tools").json()["items"]] == [
        "slack-mcp",
        "zendesk-mcp",
    ]
    assert len(client.get("/v1/secrets").json()["items"]) == 2


def test_selector(client):
    apply(client, AGENT)
    apply(client, AGENT.replace("name: veille", "name: autre").replace("homelab", "support"))

    def names(sel):
        return [
            a["name"] for a in client.get("/v1/agents", params={"selector": sel}).json()["items"]
        ]

    assert names("team=homelab") == ["veille"]
    assert names("team=support") == ["autre"]
    assert names("team=personne") == []
    assert client.get("/v1/agents", params={"selector": "team"}).status_code == 400


def test_delete(client):
    apply(client, AGENT)
    r = client.delete("/v1/agents/veille")
    assert r.status_code == 200
    assert r.json() == {"deleted": {"kind": "Agent", "name": "veille"}}
    assert client.get("/v1/agents/veille").status_code == 404
    assert client.delete("/v1/agents/veille").status_code == 404


def test_unknown_kind(client):
    r = client.get("/v1/robots")
    assert r.status_code == 404
    assert r.json()["error"] == "unknown_kind"


def test_state_survives_new_app_instance(make_client):
    """Critère de l'étape 3 : l'état survit à un redémarrage du serveur."""
    first = make_client()
    apply(first, AGENT)
    second = make_client()  # nouvelle application, même base
    r = second.get("/v1/agents/veille")
    assert r.status_code == 200
    assert r.json()["generation"] == 1
