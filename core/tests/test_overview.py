"""Vue d'ensemble du tableau de bord (étape 16, page d'accueil)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from garnison_core import runs as R
from garnison_core.budget import local_day
from garnison_core.db import ModelUsageRow, RunRow, ToolCallRow

from .test_runs import setup  # noqa: F401 - fixture partagée


def test_overview_counts_and_series(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    apply(name="autre", schedule="0 7 * * *")
    admin.post("/v1/agents/autre/pause")
    today, yesterday = local_day(), local_day() - timedelta(days=1)
    now = datetime.now(UTC)
    with sessions() as s:
        for day, cost in ((today, "0.40"), (today, "0.45"), (yesterday, "0.10")):
            s.add(
                ModelUsageRow(
                    day=day, agent="veille", provider="ollama", model="m",
                    input_tokens=100, output_tokens=50, cost_eur=Decimal(cost),
                )
            )  # fmt: skip
        ok = R.create_run(s, "veille", "manual")
        bad = R.create_run(s, "veille", "manual")
        ok.status, ok.finished_at = "succeeded", now
        bad.status, bad.finished_at, bad.error = "failed", now, "délai dépassé"
        for allowed in (True, True, False):
            s.add(
                ToolCallRow(
                    ts=now, agent="veille", tool="infra", action="ping",
                    allowed=allowed, http_status=200 if allowed else 403,
                )
            )  # fmt: skip
        s.commit()
    o = admin.get("/v1/overview", params={"days": 7}).json()
    assert o["agents"] == {"total": 2, "running": 0, "paused": 1, "failed": 0, "pending": 1}
    t = o["today"]
    assert round(t["cost"], 2) == 0.85 and t["modelCalls"] == 2 and t["tokens"] == 300
    assert (t["runsOk"], t["runsFailed"], t["toolCalls"], t["denied"]) == (1, 1, 3, 1)
    assert round(o["yesterday"]["cost"], 2) == 0.10
    assert len(o["series"]) == 7 and o["series"][-1]["day"] == today.isoformat()
    assert o["topAgents"][0]["agent"] == "veille"
    # veille : 0,85 € sur le plafond par défaut de 1 € → au-delà de 70 % ; autre en pause ;
    # le run en échec remonte aussi
    msgs = [(a["agent"], a["level"]) for a in o["attention"]]
    assert ("veille", "critical") in msgs and ("autre", "warning") in msgs
    assert any("budget du jour" in a["message"] for a in o["attention"])
    assert o["upcoming"] == []  # autre est planifié mais en pause
    admin.post("/v1/agents/autre/resume")
    up = admin.get("/v1/overview").json()["upcoming"]
    assert up[0]["agent"] == "autre" and up[0]["schedule"] == "0 7 * * *"


def test_overview_requires_admin(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    assert as_agent("faux").get("/v1/overview").status_code == 401
    assert RunRow  # (import utilisé)
