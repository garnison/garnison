import csv
import io
import json

import pytest
from garnison_core import audit
from garnison_core.db import make_sessionmaker
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

YAML = {"Content-Type": "application/yaml"}
AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
spec:
  model:
    provider: ollama
    name: m
  prompt:
    text: go
"""


@pytest.fixture
def sessions(engine, make_client):
    make_client()  # vide les tables
    return make_sessionmaker(engine)


def test_chain_verifies_and_detects_tampering(sessions, engine):
    with sessions() as s:
        for i in range(3):
            audit.record(s, "test.event", actor="admin", target=f"t{i}", cost_eur=0.001 * i)
        s.commit()
        assert audit.verify(s) == {
            "ok": True,
            "checked": 3,
            "brokenAt": None,
            "lastHash": audit.verify(s)["lastHash"],
        }
        ids = [r[0] for r in s.execute(text("SELECT id FROM audit_events ORDER BY id"))]
    # quelqu'un contourne le déclencheur (superutilisateur) et modifie une ligne
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE audit_events SET cost_eur = 0 WHERE id = :id"), {"id": ids[2]})
    with sessions() as s:
        r = audit.verify(s)
    assert r["ok"] is False and r["brokenAt"] == ids[2] and r["reason"] == "contenu modifié"


@pytest.mark.parametrize(
    "sql",
    ["UPDATE audit_events SET result = 'ok'", "DELETE FROM audit_events", "TRUNCATE audit_events"],
)
def test_append_only_trigger(sessions, engine, sql):
    with sessions() as s:
        audit.record(s, "test.event", actor="admin")
        s.commit()
    with pytest.raises(DBAPIError, match="ajout seul"), engine.begin() as conn:
        conn.execute(text(sql))


def test_agent_day_is_reconstructed(make_client, sessions):
    """Critère de l'étape 11 : la journée d'un agent se reconstitue depuis l'audit."""
    from fastapi.testclient import TestClient
    from garnison_core import runs as R
    from garnison_core.db import ToolCallRow  # noqa: F401

    admin = make_client()
    admin.post("/v1/apply", content=AGENT, headers=YAML)
    admin.post("/v1/apply", content=AGENT.replace("text: go", "text: go2"), headers=YAML)
    admin.post(
        "/v1/apply", content=AGENT.replace("text: go", "text: go2"), headers=YAML
    )  # unchanged
    run = admin.post("/v1/agents/veille/runs").json()
    with sessions() as s:
        tok = R.issue_agent_token(s, "veille")
        s.commit()
    ag = TestClient(admin.app)
    ag.headers["Authorization"] = f"Bearer {tok}"
    ag.post("/v1/agent/runs/next")
    ag.post(
        f"/v1/agent/runs/{run['id']}/finish",
        json={
            "status": "succeeded",
            "output": "RAS",
            "usage": {"inputTokens": 10, "outputTokens": 5, "toolCalls": 0},
        },
    )
    admin.post("/v1/agents/veille/pause")
    admin.post("/v1/agents/veille/resume")
    items = admin.get("/v1/audit", params={"agent": "veille", "since": "24h"}).json()["items"]
    kinds = [(i["kind"], i["action"], i["result"]) for i in items]
    assert kinds == [
        ("resource.apply", "created", "ok"),
        ("resource.apply", "configured", "ok"),
        ("run.queued", "manual", "ok"),
        ("run.started", "manual", "ok"),
        ("run.finished", "succeeded", "ok"),
        ("agent.pause", "manual", "ok"),
        ("agent.resume", "manual", "ok"),
    ]
    finished = items[4]
    assert finished["runId"] == run["id"] and finished["details"]["inputTokens"] == 10
    assert finished["durationMs"] is not None
    assert admin.get("/v1/audit/verify").json()["ok"] is True
    # export CSV
    raw = admin.get("/v1/audit", params={"agent": "veille", "format": "csv"}).text
    rows = list(csv.DictReader(io.StringIO(raw)))
    assert (
        len(rows) == 7
        and rows[4]["kind"] == "run.finished"
        and json.loads(rows[4]["details"])["outputTokens"] == 5
    )
    # filtres
    assert len(admin.get("/v1/audit", params={"kind": "run"}).json()["items"]) == 3
    assert admin.get("/v1/audit", params={"since": "pas-une-date"}).status_code == 400


def test_secret_write_audited_without_value(make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("GARNISON_MASTER_KEY_FILE", str(tmp_path / "m.key"))
    admin = make_client()
    admin.post("/v1/secrets/cle/value", json={"value": "valeur-secrete-123", "mode": "create"})
    admin.post("/v1/secrets/cle/value", json={"value": "valeur-secrete-456", "mode": "rotate"})
    items = admin.get("/v1/audit", params={"kind": "secret"}).json()["items"]
    assert [i["action"] for i in items] == ["created", "rotated"]
    assert "valeur-secrete" not in json.dumps(items)


def test_gateway_model_calls_and_refusals_audited(make_client, sessions):
    import httpx2 as httpx
    from fastapi.testclient import TestClient
    from garnison_core import runs as R
    from garnison_core.gateway import create_gateway

    admin = make_client()
    agent = AGENT.replace("provider: ollama\n    name: m", "provider: ollama\n    name: qwen")
    admin.post("/v1/apply", content=agent, headers=YAML)

    def upstream(request):
        return httpx.Response(
            200, json={"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 3}}
        )

    gw = TestClient(
        create_gateway(
            "",
            engine=sessions.kw["bind"],
            http=httpx.AsyncClient(transport=httpx.MockTransport(upstream)),
            accept_agent_token=True,
        )
    )
    with sessions() as s:
        tok = R.issue_agent_token(s, "veille")
        s.commit()

    def call(model):
        body = json.dumps({"model": model, "messages": []})
        return gw.post(
            "/openai/v1/chat/completions", content=body, headers={"Authorization": f"Bearer {tok}"}
        )

    assert call("qwen").status_code == 200
    assert call("autre-modele").status_code == 403
    items = admin.get("/v1/audit", params={"kind": "model"}).json()["items"]
    assert [(i["result"], i["target"]) for i in items] == [
        ("ok", "ollama/qwen"),
        ("denied", "autre-modele"),
    ]
    assert items[0]["details"]["inputTokens"] == 7 and items[0]["durationMs"] is not None
    assert items[1]["details"]["status"] == 403


def test_emergency_stop_pauses_everything(make_client):
    admin = make_client()
    admin.post("/v1/apply", content=AGENT, headers=YAML)
    admin.post("/v1/apply", content=AGENT.replace("name: veille", "name: tri"), headers=YAML)
    queued = admin.post("/v1/agents/tri/runs").json()
    r = admin.post("/v1/agents/pause-all", params={"reason": "fuite"}).json()
    assert sorted(r["paused"]) == ["tri", "veille"] and r["cancelledRuns"] == 1
    assert admin.get(f"/v1/runs/{queued['id']}").json()["status"] == "cancelled"
    assert admin.get("/v1/agents/veille").json()["status"]["phase"] == "paused"
    stop = admin.get("/v1/audit", params={"kind": "emergency"}).json()["items"]
    assert stop[0]["details"]["reason"] == "fuite"
    assert sorted(admin.post("/v1/agents/resume-all").json()["resumed"]) == ["tri", "veille"]
