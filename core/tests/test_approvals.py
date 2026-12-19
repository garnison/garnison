"""Étape 14 : approbations humaines."""

import asyncio
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from garnison_core import mcpgw
from garnison_core import runs as R
from garnison_core.db import ApprovalRow, make_sessionmaker

from .test_mcpgw import apply, rules_of, tool


def gated_agent(timeout=""):
    return f"""\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: messager
  labels: {{ team: homelab }}
spec:
  model:
    provider: ollama
    name: m
  prompt:
    text: go
  tools:
    - ref: messagerie
      actions: [send_message, list_messages]
  approval:
    required_for: [send_message]
{timeout}"""


@pytest.fixture
def env(engine, make_client, monkeypatch, tmp_path):
    monkeypatch.setenv("GARNISON_SIGNING_KEY_FILE", str(tmp_path / "k.pem"))
    monkeypatch.setenv("GARNISON_MCP_JWKS_FILE", str(tmp_path / "jwks.json"))
    admin = make_client()
    sessions = make_sessionmaker(engine)
    calls = []

    async def fake_call(url, token, public, args, run_id):
        calls.append((jwt.decode(token, options={"verify_signature": False}), public, args))
        return f"Message envoyé à {args['to']}.", False

    async def fake_list(url, token):
        return [
            {
                "name": "messagerie_send_message",
                "description": "Envoie",
                "schema": {"type": "object"},
            },
            {"name": "messagerie_list_messages", "description": "Lit", "schema": {}},
        ]

    admin.app.state.mcp_call_tool = fake_call
    admin.app.state.mcp_list_full = fake_list

    def setup(timeout=""):
        apply(sessions, tool("messagerie"), gated_agent(timeout))
        run = admin.post("/v1/agents/messager/runs").json()
        with sessions() as s:
            tok = R.issue_agent_token(s, "messager")
            s.commit()
        ag = make_client(token=None)
        ag.headers["Authorization"] = f"Bearer {tok}"
        ag.app.state.mcp_call_tool = fake_call
        ag.app.state.mcp_list_full = fake_list
        ag.post("/v1/agent/runs/next")
        return run["id"], ag

    return admin, sessions, setup, calls


def test_gateway_rules_keep_gated_action_for_approval_tokens(sessions_for_rules):
    sessions = sessions_for_rules
    apply(sessions, tool("messagerie"), gated_agent())
    with sessions() as s:
        rules = rules_of(mcpgw.build_config(s))
    assert (
        'jwt.sub == "messager" && mcp.tool.target == "messagerie" '
        '&& mcp.tool.name in ["list_messages"]' in rules
    )
    assert (
        'jwt.sub == "messager" && mcp.tool.target == "messagerie" '
        '&& mcp.tool.name == "send_message" && jwt.approval == "messagerie.send_message"' in rules
    )
    assert not any('in ["list_messages", "send_message"]' in r for r in rules)


@pytest.fixture
def sessions_for_rules(engine, make_client):
    make_client()
    return make_sessionmaker(engine)


def test_approve_executes_exact_arguments_once(env):
    admin, sessions, setup, calls = env
    run_id, ag = setup()
    r = ag.get("/v1/agent/approval-tools")
    assert r.status_code == 200, r.text
    assert [t["public"] for t in r.json()["items"]] == ["messagerie_send_message"]
    args = {"to": "yao", "subject": "Rapport", "body": "RAS"}
    body = {"callId": "toolu_1", "tool": "messagerie", "action": "send_message", "arguments": args}
    a = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=body).json()
    assert a["status"] == "pending"
    assert [x["id"] for x in admin.get("/v1/approvals").json()["items"]] == [a["id"]]
    r = admin.post(f"/v1/approvals/{a['id']}/approve", json={"comment": "ok"}).json()
    assert r["status"] == "executed" and r["result"] == "Message envoyé à yao."
    ((claims, public, sent),) = calls
    assert claims["sub"] == "messager" and claims["approval"] == "messagerie.send_message"
    assert claims["exp"] - claims["iat"] == 60 and public == "messagerie_send_message"
    assert sent == args
    # le worker interroge, puis (après une reprise) redemande le même appel : pas de 2e envoi
    assert ag.get(f"/v1/agent/approvals/{a['id']}").json()["status"] == "executed"
    again = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=body).json()
    assert again["id"] == a["id"] and again["status"] == "executed" and len(calls) == 1
    assert admin.post(f"/v1/approvals/{a['id']}/approve").status_code == 409
    kinds = [e["kind"] for e in admin.get("/v1/audit", params={"kind": "approval"}).json()["items"]]
    assert kinds == ["approval.requested", "approval.approved"]


def test_deny_and_expiry(env):
    admin, sessions, setup, calls = env
    run_id, ag = setup(timeout="    timeout: 10m\n")
    mk = lambda cid: {"callId": cid, "tool": "messagerie", "action": "send_message",  # noqa: E731
                      "arguments": {"to": "x", "subject": "s", "body": "b"}}  # fmt: skip
    a = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=mk("c1")).json()
    r = admin.post(f"/v1/approvals/{a['id']}/deny", json={"reason": "pas maintenant"}).json()
    assert r["status"] == "denied" and "pas maintenant" in r["result"] and calls == []
    b = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=mk("c2")).json()
    expires = datetime.fromisoformat(b["expiresAt"]) - datetime.fromisoformat(b["requestedAt"])
    assert abs(expires - timedelta(minutes=10)) < timedelta(seconds=5)
    with sessions() as s:
        s.get(ApprovalRow, b["id"]).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert ag.get(f"/v1/agent/approvals/{b['id']}").json()["status"] == "expired"
    assert admin.post(f"/v1/approvals/{b['id']}/approve").status_code == 409
    assert calls == []


def test_only_gated_actions_can_be_requested(env):
    admin, sessions, setup, calls = env
    run_id, ag = setup()
    body = {"callId": "c", "tool": "messagerie", "action": "list_messages", "arguments": {}}
    assert ag.post(f"/v1/agent/runs/{run_id}/approvals", json=body).status_code == 403


def test_webhook_notification(env, monkeypatch):
    admin, sessions, setup, calls = env
    from garnison_core import approvals_api, notify

    sent = []
    hook = {"GARNISON_APPROVAL_WEBHOOK_URL": "https://n8n.example/hook"}
    post = lambda url, json_body=None, **kw: sent.append(json_body) or (200, None)  # noqa: E731
    n = notify.Notifier(hook, post=post, executor=notify._Inline())
    monkeypatch.setattr(approvals_api, "NOTIFIER", n)
    run_id, ag = setup()
    body = {"callId": "c", "tool": "messagerie", "action": "send_message", "arguments": {"to": "y"}}
    ag.post(f"/v1/agent/runs/{run_id}/approvals", json=body)
    assert sent and sent[0]["type"] == "approval.requested"
    assert sent[0]["approval"]["arguments"] == {"to": "y"}


def test_decided_notifications_mask_secrets(env, monkeypatch):
    admin, sessions, setup, calls = env
    from garnison_core import approvals_api, notify

    secret = "s3cr3t-valeur-garnison"

    class Store:
        def plaintexts(self, session):
            return [secret]

    sent = []
    hook = {"GARNISON_APPROVAL_WEBHOOK_URL": "https://n8n.example/hook"}
    post = lambda url, json_body=None, **kw: sent.append(json_body) or (200, None)  # noqa: E731
    monkeypatch.setattr(
        approvals_api, "NOTIFIER", notify.Notifier(hook, post=post, executor=notify._Inline())
    )
    run_id, ag = setup()
    for app in (admin.app, ag.app):
        monkeypatch.setattr(app.state, "secrets", Store(), raising=False)
    mk = lambda cid: {"callId": cid, "tool": "messagerie", "action": "send_message",  # noqa: E731
                      "arguments": {"to": secret, "body": f"clé {secret}"}}  # fmt: skip
    a = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=mk("c1")).json()
    admin.post(f"/v1/approvals/{a['id']}/approve", json={"comment": secret})
    b = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=mk("c2")).json()
    with sessions() as s:
        s.get(ApprovalRow, b["id"]).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        s.commit()
    assert ag.get(f"/v1/agent/approvals/{b['id']}").json()["status"] == "expired"
    kinds = [m["type"] for m in sent]
    assert kinds.count("approval.decided") == 2, kinds
    assert calls and calls[0][2]["to"] == secret  # l'exécution reçoit bien la vraie valeur
    assert secret not in repr(sent)


def test_concurrent_decision_executes_once(env, monkeypatch):
    """Un autre décideur (ex. Telegram) l'emporte entre la lecture et la décision : 409."""
    admin, sessions, setup, calls = env
    from garnison_core import approvals_api

    run_id, ag = setup()
    body = {"callId": "c", "tool": "messagerie", "action": "send_message",
            "arguments": {"to": "x", "subject": "s", "body": "b"}}  # fmt: skip
    a = ag.post(f"/v1/agent/runs/{run_id}/approvals", json=body).json()
    real = approvals_api.expire_due

    def racing(session, rows=None, secrets=None):
        n = real(session, rows, secrets)
        if rows and rows[0].id == a["id"]:  # l'autre décideur valide pendant ce temps
            with sessions() as other:
                other.get(ApprovalRow, a["id"]).status = "approved"
                other.commit()
        return n

    monkeypatch.setattr(approvals_api, "expire_due", racing)
    r = admin.post(f"/v1/approvals/{a['id']}/approve")
    assert r.status_code == 409 and r.json()["error"] == "already_decided", r.text
    assert calls == []
    r = admin.post(f"/v1/approvals/{a['id']}/deny")
    assert r.status_code == 409 and calls == []


def test_notify_view_without_secrets_drops_payload():
    a = ApprovalRow(id=1, agent="x", tool="t", action="a", arguments={"k": "v"},
                    status="expired", result="r", comment="c")  # fmt: skip
    from garnison_core.approvals_api import notify_view

    v = notify_view(a, None)
    assert "arguments" not in v and "result" not in v and "comment" not in v


_ = asyncio
