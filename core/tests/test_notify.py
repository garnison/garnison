"""Étape 14 : notifications des approbations (ntfy, Telegram avec boutons, Slack, webhook)."""

import pytest
from garnison_core import approvals_api, notify

from .test_approvals import env  # noqa: F401 (fixture)

ENV = {
    "GARNISON_PUBLIC_URL": "https://garnison.example/",
    "GARNISON_NOTIFY_NTFY_URL": "https://ntfy.example/garnison-approvals",
    "GARNISON_NOTIFY_NTFY_TOKEN": "tk_ntfy",
    "GARNISON_NOTIFY_TELEGRAM_TOKEN": "123:ABC",
    "GARNISON_NOTIFY_TELEGRAM_CHAT_ID": "4242",
    "GARNISON_NOTIFY_SLACK_WEBHOOK_URL": "https://hooks.slack.example/T/B/x",
    "GARNISON_APPROVAL_WEBHOOK_URL": "https://n8n.example/webhook/approvals",
    "GARNISON_TIMEZONE": "Europe/Paris",
}
LEAK = "sk-ant-api03-ABCDEFGHIJKLMNOP"


class Wire:
    """Faux réseau : note chaque POST, répond comme Telegram/ntfy/Slack."""

    def __init__(self, fail: str | None = None):
        self.sent: list[tuple[str, dict, dict | None]] = []
        self.fail = fail

    def __call__(self, url, json_body=None, headers=None, timeout=10):
        if self.fail and self.fail in url:
            raise ConnectionError("canal en panne")
        self.sent.append((url, json_body, headers))
        return 200, {"ok": True, "result": {"message_id": 77}}

    def to(self, part: str) -> list[dict]:
        return [body for url, body, _ in self.sent if part in url]


@pytest.fixture
def wire(monkeypatch):
    w = Wire()
    n = notify.Notifier(ENV, post=w, executor=notify._Inline())
    monkeypatch.setattr(approvals_api, "NOTIFIER", n)
    return w


def request(setup, call_id="c1", body="RAS"):
    run_id, ag = setup()
    args = {"to": "yao", "subject": "Rapport", "body": body}
    payload = {"callId": call_id, "tool": "messagerie", "action": "send_message",
               "arguments": args}  # fmt: skip
    return ag.post(f"/v1/agent/runs/{run_id}/approvals", json=payload).json()


def click(admin, approval_id, verdict="approve", chat=4242, user=7, username="yao"):
    n = approvals_api.NOTIFIER
    update = {
        "update_id": 1,
        "callback_query": {
            "id": "cb1",
            "data": f"gsn:{verdict}:{approval_id}",
            "from": {"id": user, "username": username},
            "message": {"message_id": 77, "chat": {"id": chat}},
        },
    }
    return n.handle_update(update, admin.app.state.approval_decide)


def test_request_reaches_every_channel_with_secrets_masked(env, wire):  # noqa: F811
    admin, sessions, setup, calls = env
    a = request(setup, body=f"clé {LEAK}")
    (tg,) = wire.to("/sendMessage")
    assert tg["chat_id"] == "4242" and tg["parse_mode"] == "HTML"
    assert "messager" in tg["text"] and "messagerie.send_message" in tg["text"]
    assert LEAK not in tg["text"] and "••••" in tg["text"]
    buttons = tg["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == [f"gsn:approve:{a['id']}",
                                                     f"gsn:deny:{a['id']}"]  # fmt: skip
    assert "https://garnison.example/ui/approbations" in tg["text"]
    (ntfy,) = wire.to("ntfy.example")
    assert ntfy["topic"] == "garnison-approvals" and ntfy["priority"] == 4
    assert ntfy["click"] == "https://garnison.example/ui/approbations"
    assert f"gsn approve {a['id']}" in ntfy["message"] and LEAK not in ntfy["message"]
    ntfy_headers = [h for url, _, h in wire.sent if "ntfy.example" in url][0]
    assert ntfy_headers == {"Authorization": "Bearer tk_ntfy"}
    (slack,) = wire.to("hooks.slack")
    assert "*messager*" in slack["text"] and LEAK not in slack["text"]
    (hook,) = wire.to("n8n.example")
    assert hook["type"] == "approval.requested" and hook["approval"]["id"] == a["id"]
    assert hook["approval"]["arguments"]["body"] == "clé ••••"
    assert calls == []


def test_telegram_button_approves_and_updates_the_message(env, wire):  # noqa: F811
    admin, sessions, setup, calls = env
    a = request(setup)
    reply = click(admin, a["id"])
    assert "yao" in reply and len(calls) == 1
    got = admin.get("/v1/approvals", params={"status": "all"}).json()["items"][0]
    assert got["status"] == "executed" and got["decidedBy"] == "telegram:yao"
    events = admin.get("/v1/audit", params={"kind": "approval"}).json()["items"]
    assert [(e["kind"], e["actor"]) for e in events][-1] == ("approval.approved", "telegram:yao")
    (edit,) = wire.to("/editMessageText")
    assert edit["message_id"] == 77 and "telegram:yao" in edit["text"]
    assert "reply_markup" not in edit  # boutons retirés
    (answer,) = wire.to("/answerCallbackQuery")
    assert answer["callback_query_id"] == "cb1"
    # deuxième clic : déjà traitée, rien ne repart
    assert "déjà traitée" in click(admin, a["id"]) or "already" in click(admin, a["id"])
    assert len(calls) == 1
    decided = [b for b in wire.to("n8n.example") if b["type"] == "approval.decided"]
    assert decided[0]["approval"]["status"] == "executed"


def test_telegram_refuses_other_chats_and_users(env, wire, monkeypatch):  # noqa: F811
    admin, sessions, setup, calls = env
    a = request(setup)
    assert "autorisé" in click(admin, a["id"], chat=999) or "allowed" in click(
        admin, a["id"], chat=999
    )
    monkeypatch.setattr(approvals_api.NOTIFIER, "tg_users", {"1"})
    click(admin, a["id"], user=7)
    assert admin.get("/v1/approvals").json()["items"][0]["status"] == "pending" and calls == []
    reply = click(admin, a["id"], verdict="deny", user=1, username="")
    assert (
        admin.get("/v1/approvals", params={"status": "all"}).json()["items"][0]["decidedBy"]
        == "telegram:1"
    )
    assert calls == [] and reply


def test_dashboard_decision_and_expiry_update_telegram(env, wire):  # noqa: F811
    admin, sessions, setup, calls = env
    a = request(setup, call_id="c1")
    admin.post(f"/v1/approvals/{a['id']}/deny", json={"reason": "pas ce soir"})
    (edit,) = wire.to("/editMessageText")
    assert "admin" in edit["text"]
    from datetime import UTC, datetime, timedelta

    from garnison_core.db import ApprovalRow

    b = request(setup, call_id="c2")
    with sessions() as s:
        s.get(ApprovalRow, b["id"]).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    admin.get("/v1/approvals")
    assert len(wire.to("/editMessageText")) == 2


def test_a_broken_channel_never_blocks_a_request(env, monkeypatch):  # noqa: F811
    admin, sessions, setup, calls = env
    w = Wire(fail="api.telegram.org")
    monkeypatch.setattr(
        approvals_api, "NOTIFIER", notify.Notifier(ENV, post=w, executor=notify._Inline())
    )
    a = request(setup)
    assert a["status"] == "pending"
    assert w.to("ntfy.example") and w.to("hooks.slack") and not w.to("telegram")


def test_disabled_without_configuration():
    n = notify.Notifier({}, post=Wire(), executor=notify._Inline())
    assert not n.enabled and n.channels() == []
    n.requested({"id": 1, "agent": "a", "tool": "t", "action": "x"})
    assert n.post.sent == []
    full = notify.Notifier(ENV, post=Wire())
    assert full.channels() == ["ntfy", "telegram", "slack", "webhook"]


def test_arguments_can_be_left_out():
    w = Wire()
    n = notify.Notifier({**ENV, "GARNISON_NOTIFY_ARGUMENTS": "false"}, post=w,
                        executor=notify._Inline())  # fmt: skip
    n.requested({"id": 3, "agent": "a", "tool": "t", "action": "x",
                 "arguments": {"body": "secret métier"}, "expiresAt": None})  # fmt: skip
    assert w.sent and all("secret métier" not in str(body) for _url, body, _h in w.sent)
