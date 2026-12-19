"""Étapes 35 et 36 : planification depuis l'interface, page de statut publique."""

from datetime import UTC, datetime, timedelta

import pytest
from garnison_core import runs as R
from garnison_core.db import RunRow
from garnison_core.schedule import describe
from sqlalchemy import text

from .test_runs import _set_created, setup  # noqa: F401 - fixture partagée


@pytest.mark.parametrize(
    ("expr", "fr"),
    [
        ("0 8 * * *", "tous les jours à 8 h"),
        ("30 7 * * *", "tous les jours à 7 h 30"),
        ("0 8,18 * * *", "tous les jours à 8 h et 18 h"),
        ("* * * * *", "chaque minute"),
        ("*/15 * * * *", "toutes les 15 minutes"),
        ("0 * * * *", "toutes les heures pile"),
        ("5 * * * *", "toutes les heures, à la minute 5"),
        ("0 */6 * * *", "toutes les 6 heures"),
        ("0 9 * * 1-5", "du lundi au vendredi à 9 h"),
        ("0 10 * * 0,6", "le week-end à 10 h"),
        ("0 8 * * 1", "le lundi à 8 h"),
        ("0 8 * * 1,3,5", "les lundi, mercredi et vendredi à 8 h"),
        ("0 6 1 * *", "le 1er du mois à 6 h"),
        ("0 9-17 * * 1-5", "toutes les heures de 9 h à 17 h, du lundi au vendredi"),
        ("*/30 * * * 1-5", "toutes les 30 minutes, du lundi au vendredi"),
        ("0 8 1 1 *", "le 1er du mois en janvier à 8 h"),
    ],
)
def test_describe_in_french(expr, fr):
    assert describe(expr) == fr


def test_preview_and_errors(setup):  # noqa: F811
    admin, *_ = setup
    r = admin.get("/v1/schedule/preview", params={"expr": "0 8 * * *"}).json()
    assert r["description"] == "tous les jours à 8 h" and len(r["next"]) == 5
    nxt = [datetime.fromisoformat(x) for x in r["next"]]
    assert all(d.hour == 8 and d.minute == 0 for d in nxt) and nxt == sorted(nxt)
    bad = admin.get("/v1/schedule/preview", params={"expr": "0 25 * * *"})
    assert bad.status_code == 400 and "hors limites" in bad.json()["message"]


def test_set_schedule_from_ui_is_an_audited_revision(setup):  # noqa: F811
    admin, sessions, apply, *_ = setup
    apply()
    r = admin.put("/v1/agents/veille/schedule", json={"schedule": "0 7 * * 1-5"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["action"] == "configured" and v["description"] == "du lundi au vendredi à 7 h"
    assert all(datetime.fromisoformat(d).weekday() < 5 for d in v["next"])
    agent = admin.get("/v1/agents/veille").json()
    assert agent["schedule"] == "0 7 * * 1-5"
    revs = admin.get("/v1/agents/veille/revisions").json()["items"]
    assert revs[0]["changes"] == ["spec.trigger.schedule"]
    assert "planification" in revs[0]["note"]
    audit = admin.get("/v1/audit", params={"kind": "agent.schedule_set"}).json()["items"]
    assert audit[-1]["details"]["schedule"] == "0 7 * * 1-5"
    # même valeur : rien ne change ; null retire la planification
    same = admin.put("/v1/agents/veille/schedule", json={"schedule": "0 7 * * 1-5"})
    assert same.json()["action"] == "unchanged"
    off = admin.put("/v1/agents/veille/schedule", json={"schedule": None}).json()
    assert off["schedule"] is None and off["next"] == []
    assert admin.put("/v1/agents/veille/schedule", json={"schedule": "nope"}).status_code == 400
    absent = admin.put("/v1/agents/absent/schedule", json={"schedule": "0 7 * * *"})
    assert absent.status_code == 404


def test_new_schedule_does_not_fire_a_missed_slot(setup, engine):  # noqa: F811
    """Planifier à 15 h un agent créé hier ne lance pas l'échéance de 8 h passée."""
    admin, sessions, apply, *_ = setup
    apply()
    tz = R.timezone()
    _set_created(engine, "veille", datetime(2026, 11, 20, 12, 0, tzinfo=tz))
    admin.put("/v1/agents/veille/schedule", json={"schedule": "0 8 * * *"})
    set_at = datetime(2026, 11, 21, 15, 0, tzinfo=tz)
    with engine.begin() as conn:  # la révision qui porte la planification date de 15 h
        conn.execute(
            text("UPDATE agent_revisions SET created_at=:w WHERE agent='veille' AND "
                 "manifest->'spec'->'trigger'->>'schedule' = '0 8 * * *'"),
            {"w": set_at},
        )  # fmt: skip
    with sessions() as s:
        assert R.schedule_due_runs(s, set_at + timedelta(minutes=1)) == []
        created = R.schedule_due_runs(s, datetime(2026, 11, 22, 8, 0, 20, tzinfo=tz))
        assert [r.scheduled_for for r in created] == [datetime(2026, 11, 22, 8, 0, tzinfo=tz)]
        s.commit()


def test_schedule_history(setup, engine):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply(schedule="*/10 * * * *")
    tz = R.timezone()
    start = datetime(2026, 11, 21, 8, 0, tzinfo=tz)
    _set_created(engine, "veille", start - timedelta(minutes=1))
    with sessions() as s:
        (run,) = R.schedule_due_runs(s, start + timedelta(seconds=5))
        s.commit()
    ag = as_agent(token())
    job = ag.post("/v1/agent/runs/next").json()
    ag.post(f"/v1/agent/runs/{job['run']['id']}/finish", json={"status": "failed", "error": "boum"})
    admin.post("/v1/agents/veille/runs", json={"input": "à la main"})  # pas dans l'historique
    v = admin.get("/v1/agents/veille/schedule").json()
    assert v["description"] == "toutes les 10 minutes" and len(v["next"]) == 5
    assert [h["runId"] for h in v["history"]] == [run.id]
    h = v["history"][0]
    assert h["status"] == "failed" and h["error"] == "boum"
    assert datetime.fromisoformat(h["scheduledFor"]) == start and h["delaySeconds"] is not None


# --- Page de statut publique ------------------------------------------------------------


def _finish(sessions, agent, status, when):
    with sessions() as s:
        run = R.create_run(s, agent, "manual")
        run.status, run.started_at, run.finished_at = status, when - timedelta(seconds=3), when
        run.cost_eur = 0.1234
        s.commit()


def test_public_status_is_opt_in_and_reveals_nothing_sensitive(setup, make_client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GARNISON_STATUS_CACHE_S", "0")
    admin, sessions, apply, *_ = setup
    apply()
    apply("secrete")
    anon = make_client(token=None)
    data = anon.get("/v1/public/status").json()
    assert data["agents"] == [] and data["summary"] == "Aucun agent publié."

    bad = admin.put("/v1/agents/veille/public-status", json={"enabled": True})
    assert bad.status_code == 400 and "nom public" in bad.json()["message"]
    pub = {"enabled": True, "name": "Veille infra", "description": "Contrôle le parc."}
    r = admin.put("/v1/agents/veille/public-status", json=pub)
    assert r.status_code == 200 and r.json()["action"] == "configured"

    with sessions() as s:
        s.execute(text("UPDATE resources SET phase='running' WHERE kind='Agent'"))
        s.commit()
    now = datetime.now(UTC)
    _finish(sessions, "veille", "succeeded", now - timedelta(days=2))
    _finish(sessions, "veille", "failed", now - timedelta(days=2, minutes=5))
    _finish(sessions, "veille", "succeeded", now - timedelta(seconds=30))  # reste « aujourd'hui »
    _finish(sessions, "veille", "succeeded", now - timedelta(days=40))  # hors fenêtre
    _finish(sessions, "secrete", "failed", now - timedelta(seconds=30))

    data = anon.get("/v1/public/status").json()
    (a,) = data["agents"]
    assert a["name"] == "Veille infra" and a["state"] == "ok" and a["uptime30d"] == 66.67
    assert len(a["days"]) == 30 and a["days"][-1]["state"] == "ok"
    assert sum(d["runs"] for d in a["days"]) == 3
    assert data["allOk"] and data["summary"] == "Tous les agents sont opérationnels."

    page = anon.get("/status")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert anon.get("/statut").text == page.text
    src = page.text + str(data)
    for leak in ("veille", "secrete", "infra", "ping"):  # noms internes, outils
        assert leak not in src.lower().replace("veille infra", ""), leak
    for leak in ("0.1234", "0,1234", " EUR", "€", "<script", "boum", "qwen"):  # coûts, logs, modèle
        assert leak not in src, leak
    assert "Veille infra" in page.text and "66,67 %" in page.text

    with sessions() as s:  # un agent en pause apparaît comme tel, sans motif
        s.execute(
            text("UPDATE resources SET phase='paused', phase_reason='budget' WHERE name='veille'")
        )
        s.commit()
    a = anon.get("/v1/public/status").json()["agents"][0]
    assert a["state"] == "paused" and "budget" not in str(a)

    admin.put("/v1/agents/veille/public-status", json={"enabled": False, "name": "Veille infra"})
    assert anon.get("/v1/public/status").json()["agents"] == []


def test_public_status_is_cached(setup, make_client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GARNISON_STATUS_CACHE_S", "300")
    admin, sessions, apply, *_ = setup
    apply()
    anon = make_client(token=None)
    admin.put("/v1/agents/veille/public-status", json={"enabled": True, "name": "Veille"})
    first = anon.get("/status")
    assert first.headers["cache-control"] == "public, max-age=300"
    _finish(sessions, "veille", "failed", datetime.now(UTC))
    assert anon.get("/status").text == first.text  # servi depuis le cache
    with sessions() as s:
        assert s.query(RunRow).count() == 1
