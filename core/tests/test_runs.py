from datetime import UTC, datetime, timedelta

import pytest
from garnison_core import runs as R
from garnison_core.db import make_sessionmaker
from sqlalchemy import text

YAML = {"Content-Type": "application/yaml"}
AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: {name}
spec:
  model:
    provider: ollama
    name: qwen3.5:4b
  prompt:
    text: Fais ta tâche.
  tools:
    - ref: infra
      actions: [ping]
{trigger}"""
TOOL = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: infra
spec:
  type: mcp
  transport: http
  url: http://infra:8000/mcp
  allowedAgents:
    selector: { team: x }
"""


@pytest.fixture
def setup(make_client, engine):
    client = make_client()
    sessions = make_sessionmaker(engine)

    def apply(name="veille", schedule=None):
        trig = f'  trigger:\n    schedule: "{schedule}"\n' if schedule else ""
        body = TOOL + "---\n" + AGENT.format(name=name, trigger=trig)
        r = client.post("/v1/apply", content=body, headers=YAML)
        assert r.status_code == 200, r.text

    def token(name="veille"):
        with sessions() as s:
            t = R.issue_agent_token(s, name)
            s.commit()
        return t

    def as_agent(tok):
        c = make_client(token=None)
        c.headers["Authorization"] = f"Bearer {tok}"
        return c

    return client, sessions, apply, token, as_agent


def test_full_run_lifecycle(setup):
    admin, _, apply, token, as_agent = setup
    apply()
    r = admin.post("/v1/agents/veille/runs", json={"input": "Vérifie Samson."})
    assert r.status_code == 201
    run = r.json()
    assert (run["status"], run["trigger"], run["input"]) == ("queued", "manual", "Vérifie Samson.")
    assert run["model"] == "ollama/qwen3.5:4b"

    agent = as_agent(token())
    job = agent.post("/v1/agent/runs/next")
    assert job.status_code == 200
    job = job.json()
    assert job["run"]["id"] == run["id"] and job["run"]["status"] == "running"
    assert job["agent"]["spec"]["prompt"]["text"] == "Fais ta tâche."
    assert job["tools"]["infra"]["url"] == "http://infra:8000/mcp"
    assert job["timezone"] == "Europe/Paris"

    ev = [
        {"type": "tool.call", "message": "Appel de ping"},
        {"type": "x", "level": "warn", "message": "attention"},
    ]
    assert agent.post(f"/v1/agent/runs/{run['id']}/events", json={"events": ev}).json() == {
        "accepted": 2
    }
    done = agent.post(
        f"/v1/agent/runs/{run['id']}/finish",
        json={
            "status": "succeeded",
            "output": "RAS",
            "usage": {"inputTokens": 100, "outputTokens": 20, "toolCalls": 1},
        },
    ).json()
    assert done["status"] == "succeeded" and done["durationSeconds"] is not None

    page = admin.get(f"/v1/runs/{run['id']}/events").json()
    assert [e["message"] for e in page["items"]] == ["Appel de ping", "attention"]
    assert page["run"]["output"] == "RAS" and page["run"]["usage"]["toolCalls"] == 1
    after = page["items"][0]["id"]
    assert (
        len(admin.get(f"/v1/runs/{run['id']}/events", params={"after": after}).json()["items"]) == 1
    )
    assert [x["id"] for x in admin.get("/v1/runs", params={"agent": "veille"}).json()["items"]] == [
        run["id"]
    ]
    assert agent.post("/v1/agent/runs/next").status_code == 204  # plus rien en attente
    # un run terminé ne se termine pas deux fois
    again = agent.post(f"/v1/agent/runs/{run['id']}/finish", json={"status": "failed"})
    assert again.status_code == 409


def test_agent_token_is_required_and_scoped(setup):
    admin, _, apply, token, as_agent = setup
    apply("a")
    apply("b")
    run_b = admin.post("/v1/agents/b/runs").json()
    tok_a = token("a")
    assert as_agent("gsa.a.mauvais").post("/v1/agent/runs/next").status_code == 401
    assert as_agent("nimporte").post("/v1/agent/runs/next").status_code == 401
    # l'admin n'est pas un agent, et l'agent n'est pas admin
    assert admin.post("/v1/agent/runs/next").status_code == 401
    assert as_agent(tok_a).get("/v1/runs").status_code == 401
    # a ne voit pas le travail de b
    assert as_agent(tok_a).post("/v1/agent/runs/next").status_code == 204
    r = as_agent(tok_a).post(f"/v1/agent/runs/{run_b['id']}/finish", json={"status": "succeeded"})
    assert r.status_code == 404
    # un nouveau jeton invalide l'ancien
    token("a")
    assert as_agent(tok_a).post("/v1/agent/runs/next").status_code == 401


def test_deleting_agent_revokes_token(setup):
    admin, _, apply, token, as_agent = setup
    apply()
    tok = token()
    assert admin.delete("/v1/agents/veille").status_code == 200
    assert as_agent(tok).post("/v1/agent/runs/next").status_code == 401


def test_stale_running_run_is_resumed_on_next_claim(setup):
    admin, _, apply, token, as_agent = setup
    apply()
    first = admin.post("/v1/agents/veille/runs").json()
    admin.post("/v1/agents/veille/runs")
    agent = as_agent(token())
    assert agent.post("/v1/agent/runs/next").json()["run"]["id"] == first["id"]
    # le worker redémarre sans finir le premier run : il est repris en premier (étape 13)
    job = agent.post("/v1/agent/runs/next").json()
    assert job["run"]["id"] == first["id"] and job["run"]["resumes"] == 1
    assert job["resume"] is None  # aucun checkpoint encore : repart du début
    assert "redémarré" in job["run"]["error"]


def test_cancel_queued_run(setup):
    admin, _, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    assert admin.post(f"/v1/runs/{run['id']}/cancel").json()["status"] == "cancelled"
    assert admin.post(f"/v1/runs/{run['id']}/cancel").status_code == 409
    assert as_agent(token()).post("/v1/agent/runs/next").status_code == 204


def test_run_for_unknown_agent(setup):
    admin, *_ = setup
    assert admin.post("/v1/agents/fantome/runs").status_code == 404
    assert admin.get("/v1/runs/999999").status_code == 404


def test_output_is_truncated(setup):
    admin, _, apply, token, as_agent = setup
    apply()
    run = admin.post("/v1/agents/veille/runs").json()
    agent = as_agent(token())
    agent.post("/v1/agent/runs/next")
    agent.post(
        f"/v1/agent/runs/{run['id']}/finish", json={"status": "succeeded", "output": "x" * 200_000}
    )
    out = admin.get(f"/v1/runs/{run['id']}").json()["output"]
    assert len(out) <= R.MAX_OUTPUT_CHARS and out.endswith("(tronqué)")


# --- Planificateur ---------------------------------------------------------------------


def _set_created(engine, name, when):
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE resources SET created_at=:w WHERE kind='Agent' AND name=:n"),
            {"w": when, "n": name},
        )
        conn.execute(
            text("UPDATE agent_revisions SET created_at=:w WHERE agent=:n"),
            {"w": when, "n": name},
        )


def test_scheduler_creates_one_run_per_due_time(setup, engine):
    admin, sessions, apply, *_ = setup
    apply(schedule="0 7 * * *")
    tz = R.timezone()
    _set_created(engine, "veille", datetime(2026, 11, 20, 12, 0, tzinfo=tz))
    with sessions() as s:
        assert R.schedule_due_runs(s, datetime(2026, 11, 21, 6, 59, tzinfo=tz)) == []
        created = R.schedule_due_runs(s, datetime(2026, 11, 21, 7, 0, 30, tzinfo=tz))
        assert len(created) == 1
        assert created[0].scheduled_for == datetime(2026, 11, 21, 7, 0, tzinfo=tz)
        assert created[0].trigger == "schedule"
        # même échéance, run toujours en attente : rien de plus
        assert R.schedule_due_runs(s, datetime(2026, 11, 21, 7, 5, tzinfo=tz)) == []
        s.commit()


def test_scheduler_skips_when_a_run_is_waiting_and_does_not_burst(setup, engine):
    admin, sessions, apply, token, as_agent = setup
    apply(schedule="*/10 * * * *")
    tz = R.timezone()
    start = datetime(2026, 11, 21, 8, 0, tzinfo=tz)
    _set_created(engine, "veille", start - timedelta(minutes=1))
    with sessions() as s:
        assert len(R.schedule_due_runs(s, start + timedelta(seconds=5))) == 1
        s.commit()
    with sessions() as s:  # le run de 8h00 attend toujours : pas de run à 8h10
        assert R.schedule_due_runs(s, start + timedelta(minutes=10, seconds=5)) == []
    agent = as_agent(token())
    job = agent.post("/v1/agent/runs/next").json()
    agent.post(f"/v1/agent/runs/{job['run']['id']}/finish", json={"status": "succeeded"})
    with sessions() as s:  # 2 h plus tard : une seule rattrapée, la plus récente
        created = R.schedule_due_runs(s, start + timedelta(hours=2, minutes=1))
        assert len(created) == 1
        assert created[0].scheduled_for == start + timedelta(hours=2)


def test_scheduler_ignores_unscheduled_and_paused_agents(setup, engine):
    admin, sessions, apply, *_ = setup
    apply("manuel")
    apply("pause", schedule="* * * * *")
    with engine.begin() as conn:
        conn.execute(text("UPDATE resources SET phase='paused' WHERE name='pause'"))
    with sessions() as s:
        assert R.schedule_due_runs(s, datetime.now(UTC) + timedelta(hours=1)) == []


def test_pause_and_resume_endpoints(setup):
    admin, sessions, apply, *_ = setup
    apply()
    r = admin.post("/v1/agents/veille/pause")
    assert r.status_code == 200 and r.json()["phase"] == "paused"
    assert admin.get("/v1/agents/veille").json()["status"]["phase"] == "paused"
    r = admin.post("/v1/agents/veille/resume")
    assert r.json() == {"agent": "veille", "phase": "pending", "warning": None}
    assert admin.post("/v1/agents/veille/resume").status_code == 409
    assert admin.post("/v1/agents/fantome/pause").status_code == 404


def test_agent_summary_shows_budget(setup):
    admin, sessions, apply, *_ = setup
    apply()
    from garnison_core.budget import local_day
    from garnison_core.db import ModelUsageRow

    with sessions() as s:
        s.add(
            ModelUsageRow(
                day=local_day(), agent="veille", provider="ollama", model="m", cost_eur=0.25
            )
        )
        s.commit()
    b = admin.get("/v1/agents").json()["items"][0]["budget"]
    assert b == {
        "spentTodayEur": 0.25,
        "maxCostPerDayEur": 1.0,
        "source": "défaut",
        "pausedUntil": None,
    }
    assert admin.get("/v1/agents/veille").json()["budget"]["spentTodayEur"] == 0.25


def test_paused_agent_gets_no_run_until_resumed(setup):
    """Défaut J7 : un run lancé juste après `gsn pause` doit rester en file."""
    admin, sessions, apply, token, as_agent = setup
    apply()
    agent = as_agent(token())
    admin.post("/v1/agents/veille/pause")
    run = admin.post("/v1/agents/veille/runs").json()
    assert agent.post("/v1/agent/runs/next").status_code == 204
    assert admin.get(f"/v1/runs/{run['id']}").json()["status"] == "queued"
    assert admin.post(f"/v1/runs/{run['id']}/cancel").json()["status"] == "cancelled"
    admin.post("/v1/agents/veille/resume")
    second = admin.post("/v1/agents/veille/runs").json()
    assert agent.post("/v1/agent/runs/next").json()["run"]["id"] == second["id"]


def test_resume_warning_formats_small_amounts(setup):
    admin, sessions, apply, *_ = setup
    apply()
    from garnison_core.budget import local_day
    from garnison_core.db import ModelUsageRow

    with sessions() as s:
        s.add(
            ModelUsageRow(day=local_day(), agent="veille", provider="ollama", model="m", cost_eur=2)
        )
        s.commit()
    admin.post("/v1/agents/veille/pause")
    warning = admin.post("/v1/agents/veille/resume").json()["warning"]
    assert "2,00 € sur 1,00 €" in warning
