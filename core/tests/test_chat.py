"""Étape 26 : chat en direct avec un agent."""

import threading
import time

from garnison_core.chat import normalize
from garnison_core.db import RunEventRow, RunRow

from .test_runs import setup  # noqa: F401 - fixture partagée


def test_session_turns_and_history(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    ag = as_agent(token())
    s = admin.post("/v1/agents/veille/sessions").json()
    t1 = admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "Bonjour, qui es-tu ?"})
    assert t1.status_code == 200 and t1.json()["status"] == "queued"
    # une seule réponse à la fois
    busy = admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "encore"})
    assert busy.status_code == 409 and busy.json()["error"] == "busy"
    job = ag.post("/v1/agent/runs/next").json()
    assert job["run"]["trigger"] == "chat" and job["session"] == {
        "id": s["id"],
        "family": None,
        "messages": [],
        "turns": 0,
    }
    conv = [
        {"role": "user", "content": "Bonjour, qui es-tu ?"},
        {"role": "assistant", "content": "La veille."},
    ]
    refused = {"tool": "infra_ping", "error": True, "text": "Action refusée par la passerelle MCP"}
    events = [
        {"type": "message", "message": "La veille.", "data": {"text": "La veille."}},
        {"type": "tool.call", "message": "Appel", "data": {"tool": "infra_ping", "args": {}}},
        {"type": "tool.result", "level": "warn", "message": "refusé", "data": refused},
        {"type": "model.response", "message": "10 tokens"},
    ]
    rid = job["run"]["id"]
    ag.post(f"/v1/agent/runs/{rid}/events", json={"events": events})
    finish = {"status": "succeeded", "output": "La veille."}
    ag.post(
        f"/v1/agent/runs/{rid}/finish",
        json={**finish, "conversation": {"family": "openai", "messages": conv}},
    )
    chat = admin.get(f"/v1/sessions/{s['id']}").json()
    assert chat["turns"] == 1 and chat["title"] == "Bonjour, qui es-tu ?"
    types = [e["type"] for e in chat["exchanges"][0]["events"]]
    assert types == [
        "message",
        "tool_call",
        "tool_result",
    ]  # model.response n'intéresse pas le chat
    refusal = chat["exchanges"][0]["events"][2]
    assert (
        refusal["error"] and "refusée" in refusal["text"]
    )  # le refus s'affiche, la session continue
    # deuxième tour : l'historique est transmis au worker
    admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "Et ensuite ?"})
    job2 = ag.post("/v1/agent/runs/next").json()
    assert job2["session"]["messages"] == conv and job2["session"]["family"] == "openai"
    assert [x["id"] for x in admin.get("/v1/agents/veille/sessions").json()["items"]] == [s["id"]]


def test_paused_agent_and_unknown_session(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    s = admin.post("/v1/agents/veille/sessions").json()
    admin.post("/v1/agents/veille/pause")
    r = admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "x"})
    assert r.status_code == 409 and r.json()["error"] == "agent_paused"
    assert admin.post("/v1/sessions/999/messages", json={"text": "x"}).status_code == 404
    assert admin.post("/v1/agents/inconnu/sessions").status_code == 404


def test_long_poll_picks_up_a_run_created_while_waiting(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    ag = as_agent(token())
    s = admin.post("/v1/agents/veille/sessions").json()

    def later():
        time.sleep(1.0)
        admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "vite"})

    threading.Thread(target=later).start()
    t0 = time.monotonic()
    r = ag.post("/v1/agent/runs/next", params={"wait": 10})
    assert r.status_code == 200 and r.json()["run"]["input"] == "vite"
    assert time.monotonic() - t0 < 6  # pris pendant l'attente, sans attendre la fin
    ag.post(f"/v1/agent/runs/{r.json()['run']['id']}/finish", json={"status": "succeeded"})
    t0 = time.monotonic()
    assert ag.post("/v1/agent/runs/next", params={"wait": 1}).status_code == 204
    assert time.monotonic() - t0 >= 0.9


def test_normalize_ignores_noise():
    run = RunRow(id=1, agent="a", generation=1, trigger="chat")
    e = RunEventRow(id=5, run_id=1, type="model.response", level="info", message="x")
    assert normalize(e, run) is None
    e = RunEventRow(
        id=6,
        run_id=1,
        type="approval.waiting",
        level="warn",
        message="attend",
        data={"approval": 3},
    )
    assert normalize(e, run)["type"] == "approval" and normalize(e, run)["approval"] == 3


def test_model_switch_agent_session_and_cost_by_model(setup):  # noqa: F811
    from decimal import Decimal

    from garnison_core.db import ModelUsageRow

    admin, sessions, apply, token, as_agent = setup
    apply()
    declared = admin.get("/v1/agents/veille").json()["model"]
    # Une clé est requise pour un fournisseur cloud qui n'en a pas dans le manifeste.
    r = admin.put("/v1/agents/veille/model", json={"model": "anthropic/claude-haiku-5-5"})
    assert r.status_code == 400 and r.json()["error"] == "missing_secret"
    r = admin.put("/v1/agents/veille/model", json={"model": "nimporte"})
    assert r.status_code == 400 and r.json()["error"] == "bad_model"
    ref = {"provider": "anthropic", "name": "claude-haiku-5-5", "secretRef": "cle"}
    r = admin.put("/v1/agents/veille/model", json={"model": ref})
    assert r.status_code == 200 and r.json()["override"]["secretRef"] == "cle"
    a = admin.get("/v1/agents/veille").json()
    assert a["model"] == "anthropic/claude-haiku-5-5"
    assert a["modelOverride"] == {"model": "anthropic/claude-haiku-5-5", "declared": declared}
    assert a["generation"] == 1  # aucun redéploiement
    assert admin.put("/v1/agents/veille/model", json={"model": None}).json()["model"] == declared

    # Conversation : modèle choisi dans le chat, effectif au tour suivant.
    s = admin.post("/v1/agents/veille/sessions").json()
    r = admin.put(f"/v1/sessions/{s['id']}/model", json={"model": "ollama/llama3.2:3b"})
    assert r.status_code == 200 and r.json()["model"] == "ollama/llama3.2:3b"
    turn = admin.post(f"/v1/sessions/{s['id']}/messages", json={"text": "salut"}).json()
    with sessions() as db:
        run = db.get(RunRow, turn["runId"])
        assert run.model_override["name"] == "llama3.2:3b"
        assert run.model_override["provider"] == "ollama"
        for model, cost in (("llama3.2:3b", "0"), ("qwen2.5:3b", "0"), ("llama3.2:3b", "0")):
            db.add(ModelUsageRow(day=run.queued_at.date(), agent="veille", run_id=run.id,
                                 provider="ollama", model=model, input_tokens=10, output_tokens=5,
                                 cost_eur=Decimal(cost), price_known=True))  # fmt: skip
        db.commit()
    chat = admin.get(f"/v1/sessions/{s['id']}").json()
    assert chat["model"] == "ollama/llama3.2:3b" and chat["agentModel"] == declared
    by = {m["model"]: m for m in chat["costByModel"]}
    assert by["ollama/llama3.2:3b"]["calls"] == 2 and by["ollama/qwen2.5:3b"]["tokens"] == 15
    assert chat["exchanges"][0]["models"] == ["ollama/llama3.2:3b", "ollama/qwen2.5:3b"]
