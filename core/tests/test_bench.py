"""Étape 31 : banc d'essai, une même tâche sur plusieurs modèles."""

from datetime import UTC, datetime, timedelta

from garnison_core.db import RunRow

from .test_runs import setup  # noqa: F401 - fixture partagée

TASK = {
    "name": "cibles",
    "input": "Combien de cibles sont up ?",
    "expect": {"contains": ["prometheus"], "maxToolCalls": 3},
}


def test_bench_runs_each_model_and_picks_cheapest_success(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    models = [
        "ollama/qwen2.5:3b",
        "ollama/llama3.2:3b",
        {"provider": "anthropic", "name": "claude-haiku-5-5", "secretRef": "cle"},
    ]
    r = admin.post("/v1/agents/veille/bench", json={"models": models, "task": TASK})
    assert r.status_code == 200, r.text
    b = r.json()
    assert [x["model"] for x in b["results"]] == [
        "ollama/qwen2.5:3b",
        "ollama/llama3.2:3b",
        "anthropic/claude-haiku-5-5",
    ]
    assert not b["done"] and b["winner"] is None

    # Le worker exécute chaque run avec le modèle imposé (lu par la passerelle).
    ag = as_agent(token())
    outcomes = [
        ("succeeded", "Prometheus : 4 cibles up.", 0.0, 2, 30),  # gratuit, réussi, lent
        ("succeeded", "4 cibles.", 0.0, 1, 5),  # gratuit mais rate l'attente
        ("succeeded", "prometheus, cadvisor… 4 up", 0.0004, 2, 3),  # réussi, payant
    ]
    for status, output, cost, tools, secs in outcomes:
        job = ag.post("/v1/agent/runs/next").json()
        rid = job["run"]["id"]
        ag.post(f"/v1/agent/runs/{rid}/finish", json={"status": status, "output": output})
        with sessions() as s:
            run = s.get(RunRow, rid)
            assert run.trigger == "bench" and run.model_override
            run.cost_eur, run.tool_calls = cost, tools
            run.started_at = datetime.now(UTC) - timedelta(seconds=secs)
            run.finished_at = datetime.now(UTC)
            s.commit()
    b = admin.get(f"/v1/benches/{b['id']}").json()
    assert b["done"]
    res = {x["model"]: x for x in b["results"]}
    assert (
        res["ollama/llama3.2:3b"]["success"] is False
        and "prometheus" in res["ollama/llama3.2:3b"]["reason"]
    )
    assert (
        res["ollama/qwen2.5:3b"]["success"]
        and 29_000 <= res["ollama/qwen2.5:3b"]["latencyMs"] <= 31_000
    )
    assert b["winner"] == "ollama/qwen2.5:3b"  # le moins cher qui réussit
    assert admin.get("/v1/benches").json()["items"][0]["id"] == b["id"]


def test_bench_validation(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    bad = [
        ({"models": [], "task": TASK}, "bad_models"),
        ({"models": ["ollama/x"], "task": {"expect": {}}}, "bad_task"),
        ({"models": ["ollama/x"], "task": {"input": "x", "expect": {"regex": "("}}}, "bad_task"),
        ({"models": ["ollama/x"], "task": {"input": "x", "expect": {"contient": "y"}}}, "bad_task"),
        ({"models": ["anthropic/claude-haiku-5-5"], "task": TASK}, "missing_secret"),
    ]
    for body, err in bad:
        r = admin.post("/v1/agents/veille/bench", json=body)
        assert r.status_code == 400 and r.json()["error"] == err, (body, r.text)
