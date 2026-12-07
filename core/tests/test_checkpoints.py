"""Étape 13 : checkpoints, reprise automatique après coupure, gsn resume --from."""

from garnison_core import runs as R
from garnison_core.db import RunRow

from .test_runs import setup  # noqa: F401 - fixture partagée


def _ckpt(agent, run_id, n, kind="step"):
    state = {
        "family": "openai",
        "messages": [{"role": "user", "content": f"m{i}"} for i in range(n)],
    }
    body = {"kind": kind, "step": n, "state": state, "usage": {"inputTokens": n, "toolCalls": n}}
    r = agent.post(f"/v1/agent/runs/{run_id}/checkpoint", json=body)
    assert r.status_code == 200, r.text
    return r.json()["seq"]


def _interrupt(sessions, run_id, why="coupure"):
    with sessions() as s:
        resumed = R.interrupt_run(s, s.get(RunRow, run_id), why)
        s.commit()
    return resumed


def test_interrupted_run_resumes_from_last_checkpoint(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    assert agent.post("/v1/agent/runs/next").json()["resume"] is None
    assert [_ckpt(agent, run["id"], n) for n in (1, 2, 3)] == [1, 2, 3]
    assert _interrupt(sessions, run["id"]) is True
    job = agent.post("/v1/agent/runs/next").json()
    assert job["run"]["id"] == run["id"] and job["run"]["resumes"] == 1
    assert job["resume"]["seq"] == 3 and len(job["resume"]["state"]["messages"]) == 3
    # le worker termine : le run est un succès, une seule ligne de run
    agent.post(f"/v1/agent/runs/{run['id']}/finish", json={"status": "succeeded", "output": "ok"})
    assert admin.get(f"/v1/runs/{run['id']}").json()["status"] == "succeeded"
    kinds = [e["kind"] for e in admin.get("/v1/audit", params={"run": run["id"]}).json()["items"]]
    assert kinds == ["run.queued", "run.started", "run.interrupted", "run.started", "run.finished"]


def test_retention_keeps_last_n(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    agent.post("/v1/agent/runs/next")
    for n in range(1, 14):
        _ckpt(agent, run["id"], n)
    items = admin.get(f"/v1/runs/{run['id']}/checkpoints").json()["items"]
    assert [c["seq"] for c in items] == list(range(4, 14))  # retain par défaut : 10
    assert items[-1]["messages"] == 13 and items[-1]["usage"]["toolCalls"] == 13


def test_resumes_are_capped_and_manual_disables_them(setup, make_client):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    for _ in range(3):
        agent.post("/v1/agent/runs/next")
        assert _interrupt(sessions, run["id"]) is True
    agent.post("/v1/agent/runs/next")
    assert _interrupt(sessions, run["id"]) is False
    r = admin.get(f"/v1/runs/{run['id']}").json()
    assert r["status"] == "failed" and "reprises épuisées (3)" in r["error"]

    with sessions() as s:
        row = R.agent_row(s, "veille")
        row.manifest = {
            **row.manifest,
            "spec": {**row.manifest["spec"], "checkpoint": {"every": "manual"}},
        }
        s.commit()
    run2 = admin.post("/v1/agents/veille/runs").json()
    agent.post("/v1/agent/runs/next")
    assert _interrupt(sessions, run2["id"]) is False
    assert "checkpoint.every: manual" in admin.get(f"/v1/runs/{run2['id']}").json()["error"]


def test_resume_from_a_given_checkpoint(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    agent.post("/v1/agent/runs/next")
    for n in (1, 2, 3):
        _ckpt(agent, run["id"], n)
    agent.post(
        f"/v1/agent/runs/{run['id']}/finish", json={"status": "failed", "error": "mauvaise piste"}
    )
    admin.post("/v1/agents/veille/pause")
    r = admin.post("/v1/agents/veille/resume", params={"from": 2})
    assert r.status_code == 200, r.text
    assert r.json()["run"] == {"id": run["id"], "resumeFrom": 2} and r.json()["phase"] == "pending"
    job = agent.post("/v1/agent/runs/next").json()
    assert job["resume"]["seq"] == 2 and len(job["resume"]["state"]["messages"]) == 2
    assert admin.post("/v1/agents/veille/resume", params={"from": 9}).status_code == 409
    # (run en cours : impossible) ; checkpoint inexistant sur un run terminé
    agent.post(f"/v1/agent/runs/{run['id']}/finish", json={"status": "failed", "error": "x"})
    r = admin.post("/v1/agents/veille/resume", params={"from": 9, "run": run["id"]})
    assert r.status_code == 404 and "gsn checkpoints" in r.json()["message"]


def test_checkpoint_refused_when_not_running(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    r = agent.post(f"/v1/agent/runs/{run['id']}/checkpoint", json={"state": {}})
    assert r.status_code == 409


def test_nul_characters_are_accepted(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    agent.post("/v1/agent/runs/next")
    state = {"messages": [{"role": "tool", "content": "binaire\x00ici"}], "seen": {"a\x00b": 1}}
    r = agent.post(f"/v1/agent/runs/{run['id']}/checkpoint", json={"state": state})
    assert r.status_code == 200, r.text
    with sessions() as s:
        cp = R.latest_checkpoint(s, run["id"])
        assert cp.state["messages"][0]["content"] == "binaire\ufffdici"
