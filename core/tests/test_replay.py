"""Étape 27 : replay de sessions et partage expurgé."""

from datetime import UTC, datetime, timedelta

from garnison_core.db import ShareLinkRow

from .test_runs import setup  # noqa: F401 - fixture partagée

SECRET = "valeur-tres-secrete-123"


def chat_with_two_turns(admin, ag, sid):
    """Deux tours : le premier appelle un outil (avec checkpoint), le second répond."""
    admin.post(f"/v1/sessions/{sid}/messages", json={"text": "Vérifie Moses."})
    rid = ag.post("/v1/agent/runs/next").json()["run"]["id"]
    leak = f"jeton {SECRET} et clé sk-ant-api03-ABCDEFGHIJKLMNOP"
    call = {"tool": "infra_ping", "args": {"host": "moses"}}
    ag.post(f"/v1/agent/runs/{rid}/events", json={"events": [
        {"type": "message", "message": "Je regarde.", "data": {"text": "Je regarde."}},
        {"type": "tool.call", "message": "Appel", "data": call},
    ]})  # fmt: skip
    ag.post(
        f"/v1/agent/runs/{rid}/checkpoint",
        json={"kind": "tool_call", "step": 1, "state": {"messages": []}},
    )
    result = {"tool": "infra_ping", "error": False, "text": leak}
    ag.post(
        f"/v1/agent/runs/{rid}/events",
        json={"events": [{"type": "tool.result", "message": "ok", "data": result}]},
    )
    ag.post(f"/v1/agent/runs/{rid}/finish", json={"status": "succeeded", "output": "Moses répond."})
    admin.post(f"/v1/sessions/{sid}/messages", json={"text": "Merci."})
    rid2 = ag.post("/v1/agent/runs/next").json()["run"]["id"]
    ag.post(
        f"/v1/agent/runs/{rid2}/finish", json={"status": "succeeded", "output": "Avec plaisir."}
    )
    return rid, rid2


def test_session_replay_is_ordered_with_checkpoints(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    ag = as_agent(token())
    sid = admin.post("/v1/agents/veille/sessions").json()["id"]
    rid, rid2 = chat_with_two_turns(admin, ag, sid)
    r = admin.get(f"/v1/sessions/{sid}/replay").json()
    seq = [(s["type"], s.get("role"), s["runId"]) for s in r["steps"]]
    assert seq == [
        ("message", "user", rid), ("message", "assistant", rid), ("tool_call", None, rid),
        ("tool_result", None, rid), ("message", "assistant", rid), ("turn_end", None, rid),
        ("message", "user", rid2), ("message", "assistant", rid2), ("turn_end", None, rid2),
    ]  # fmt: skip
    steps = r["steps"]
    assert steps[2]["checkpoint"] is None and steps[3]["checkpoint"] == {"runId": rid, "seq": 1}
    assert [s["i"] for s in steps] == list(range(len(steps)))
    assert all(a["offsetMs"] <= b["offsetMs"] for a, b in zip(steps, steps[1:], strict=False))
    assert r["toolCalls"] == 1 and r["title"] == "Vérifie Moses."
    assert admin.get(f"/v1/runs/{rid}/replay").json()["steps"][-1]["type"] == "turn_end"


def test_share_link_is_public_redacted_and_revocable(setup, make_client, monkeypatch, tmp_path):  # noqa: F811
    _, sessions, apply, token, as_agent = setup
    monkeypatch.setenv("GARNISON_MASTER_KEY_FILE", str(tmp_path / "master.key"))
    admin = (
        make_client()
    )  # clients créés avec une clé maître : les secrets sont connus et masquables
    apply()
    assert (
        admin.post("/v1/secrets/jeton/value", json={"value": SECRET, "mode": "create"}).status_code
        == 200
    )
    ag = as_agent(token())
    sid = admin.post("/v1/agents/veille/sessions").json()["id"]
    chat_with_two_turns(admin, ag, sid)
    link = admin.post("/v1/replays", json={"kind": "session", "id": sid}).json()
    assert link["path"] == f"/ui/partage/{link['token']}"
    anon = make_client(token=None)
    pub = anon.get(f"/v1/public/replays/{link['token']}")
    assert pub.status_code == 200 and pub.json()["shared"] is True
    text = str(pub.json())
    assert SECRET not in text and "sk-ant-api03-ABCDEFGHIJKLMNOP" not in text and "••••" in text
    # l'administrateur, lui, voit la version complète
    assert SECRET in str(admin.get(f"/v1/sessions/{sid}/replay").json())
    links = admin.get("/v1/replays").json()["items"]
    assert links[0]["views"] == 1 and links[0]["active"] and "token" not in links[0]
    admin.delete(f"/v1/replays/{link['id']}")
    assert anon.get(f"/v1/public/replays/{link['token']}").status_code == 404
    # expiration
    link2 = admin.post("/v1/replays", json={"kind": "run", "id": 1, "days": 1}).json()
    with sessions() as s:
        s.get(ShareLinkRow, link2["id"]).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert anon.get(f"/v1/public/replays/{link2['token']}").status_code == 404
    assert anon.get("/v1/public/replays/faux").status_code == 404
    assert admin.post("/v1/replays", json={"kind": "session", "id": 999}).status_code == 404
    kinds = [e["kind"] for e in admin.get("/v1/audit", params={"kind": "replay"}).json()["items"]]
    assert kinds[:2] == ["replay.shared", "replay.revoked"]
