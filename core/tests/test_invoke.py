"""Étape 15 : agents exposés en API."""

import hashlib
import hmac
import json
import threading
import time
from types import SimpleNamespace as NS

import pytest
from garnison_core import invoke as I
from garnison_core import runs as R

from .test_runs import setup  # noqa: F401 - fixture partagée


@pytest.fixture
def api(setup):  # noqa: F811
    admin, sessions, apply, token, as_agent = setup
    apply()
    apply(name="autre")

    def key(name="n8n", **kw):
        body = {"name": name, "agents": ["veille"], "webhookAllow": ["http://n8n.local:5678/"]}
        body.update(kw)
        r = admin.post("/v1/api-clients", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    def as_client(k):
        c = as_agent("x")
        c.headers["Authorization"] = f"Bearer {k}"
        return c

    def work(agent_name="veille", output="Fait.", delay=0.3):
        """Un worker factice qui prend le run et le termine."""
        ag = as_agent(token(agent_name))

        def go():
            time.sleep(delay)
            deadline = time.monotonic() + 20
            r = ag.post("/v1/agent/runs/next")
            while r.status_code == 204 and time.monotonic() < deadline:  # run pas encore créé
                time.sleep(0.2)
                r = ag.post("/v1/agent/runs/next")
            job = r.json()
            ag.post(
                f"/v1/agent/runs/{job['run']['id']}/finish",
                json={"status": "succeeded", "output": output,
                      "usage": {"inputTokens": 11, "outputTokens": 4}},
            )  # fmt: skip

        t = threading.Thread(target=go)
        t.start()
        return t

    return admin, sessions, key, as_client, work


def test_async_invoke_and_signed_webhook(api):
    admin, sessions, key, as_client, work = api
    k = key()
    assert k["key"].startswith("gsk.n8n.") and len(k["webhookSecret"]) == 64
    c = as_client(k["key"])
    r = c.post(
        "/v1/agents/veille/invoke",
        json={"input": "Résume.", "mode": "async", "webhook": "http://n8n.local:5678/webhook/x"},
    )
    assert r.status_code == 202 and r.json()["status"] == "queued"
    run_id = r.json()["id"]
    work().join()
    assert c.get(f"/v1/invocations/{run_id}").json()["status"] == "succeeded"
    sent = []

    def post(url, content, headers):
        sent.append((url, content, headers))
        return NS(status_code=200)

    with sessions() as s:
        assert I.deliver_due(s, post=post) == [f"run #{run_id} : webhook delivered (ok)"]
        s.commit()
    ((url, body, headers),) = sent
    assert url == "http://n8n.local:5678/webhook/x"
    payload = json.loads(body)
    assert payload["run"]["output"] == "Fait." and payload["run"]["usage"]["inputTokens"] == 11
    ts, mac = (p.split("=", 1)[1] for p in headers["X-Garnison-Signature"].split(","))
    expected = hmac.new(k["webhookSecret"].encode(), f"{ts}.".encode() + body, hashlib.sha256)
    assert mac == expected.hexdigest()
    with sessions() as s:  # livré une fois seulement
        assert I.deliver_due(s, post=post) == [] and len(sent) == 1
    view = c.get(f"/v1/invocations/{run_id}").json()
    assert view["webhook"] == {"status": "delivered", "attempts": 1, "error": None}


def test_webhook_retries_then_fails(api):
    admin, sessions, key, as_client, work = api
    c = as_client(key()["key"])
    body = {"input": "x", "mode": "async", "webhook": "http://n8n.local:5678/w"}
    run_id = c.post("/v1/agents/veille/invoke", json=body).json()["id"]
    work().join()

    def down(url, content, headers):
        raise ConnectionError("n8n arrêté")

    for _ in range(len(I.WEBHOOK_BACKOFF_S) + 1):
        with sessions() as s:
            I.deliver_due(s, post=down)
            run = s.get(R.RunRow, run_id)
            run.webhook_next_at = I._now() if run.webhook_status == "pending" else None
            s.commit()
    with sessions() as s:
        run = s.get(R.RunRow, run_id)
        assert run.webhook_status == "failed" and run.webhook_attempts == 6
        assert "n8n arrêté" in run.webhook_error


def test_sync_invoke_waits_for_result(api):
    admin, sessions, key, as_client, work = api
    c = as_client(key()["key"])
    t = work(output="Tout va bien.")
    r = c.post("/v1/agents/veille/invoke", json={"input": "État ?", "timeout": 10})
    t.join()
    assert r.status_code == 200 and r.json()["output"] == "Tout va bien."
    # sans worker : délai atteint, 202 et adresse de suivi
    r = c.post("/v1/agents/veille/invoke", json={"input": "État ?", "timeout": 1})
    assert r.status_code == 202 and r.json()["poll"] == f"/v1/invocations/{r.json()['id']}"


def test_access_limits_and_isolation(api):
    admin, sessions, key, as_client, work = api
    c = as_client(key(rate="2/m", quota="3/d")["key"])
    ok = {"input": "x", "mode": "async"}
    assert c.post("/v1/agents/autre/invoke", json=ok).status_code == 403  # agent non autorisé
    bad_hook = {**ok, "webhook": "http://192.168.1.1/admin"}
    r = c.post("/v1/agents/veille/invoke", json=bad_hook)
    assert r.status_code == 403 and r.json()["error"] == "webhook_not_allowed"
    first = c.post("/v1/agents/veille/invoke", json=ok).json()["id"]
    assert c.post("/v1/agents/veille/invoke", json=ok).status_code == 202
    r = c.post("/v1/agents/veille/invoke", json=ok)
    assert r.status_code == 429 and r.headers["Retry-After"] == "60"
    # un autre client ne voit pas les invocations du premier
    other = as_client(key("script", agents=["*"])["key"])
    assert other.get(f"/v1/invocations/{first}").status_code == 404
    assert admin.get(f"/v1/invocations/{first}").status_code == 200
    # révocation
    admin.delete("/v1/api-clients/n8n")
    assert c.post("/v1/agents/veille/invoke", json=ok).status_code == 401
    assert as_client("gsk.n8n.faux").get(f"/v1/invocations/{first}").status_code == 401
    clients = {x["name"]: x for x in admin.get("/v1/api-clients").json()["items"]}
    assert clients["n8n"]["revoked"] and clients["n8n"]["usedToday"] == 2
    assert "key" not in clients["n8n"] and "webhookSecret" not in clients["n8n"]


def test_quota_per_day(api):
    admin, sessions, key, as_client, work = api
    c = as_client(key(rate="50/m", quota="2/d")["key"])
    ok = {"input": "x", "mode": "async"}
    assert [c.post("/v1/agents/veille/invoke", json=ok).status_code for _ in range(3)] == [
        202,
        202,
        429,
    ]


def test_openai_compatible_endpoint(api):
    admin, sessions, key, as_client, work = api
    c = as_client(key()["key"])
    t = work(output="Moses répond.")
    r = c.post(
        "/v1/chat/completions",
        json={
            "model": "agent/veille",
            "messages": [
                {"role": "system", "content": "Sois bref."},
                {"role": "user", "content": "Moses répond ?"},
            ],
        },
    )
    t.join()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["object"] == "chat.completion" and body["model"] == "agent/veille"
    assert body["choices"][0]["message"] == {"role": "assistant", "content": "Moses répond."}
    assert body["usage"] == {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}
    run = admin.get(f"/v1/runs/{body['id'].removeprefix('garnison-run-')}").json()
    assert "[system] Sois bref." in run["input"] and run["trigger"] == "api"
    err = c.post("/v1/chat/completions", json={"model": "gpt-4", "messages": []})
    assert err.status_code == 400 and "agent/" in err.json()["error"]["message"]
    err = c.post(
        "/v1/chat/completions",
        json={
            "model": "agent/veille",
            "stream": True,
            "messages": [{"role": "user", "content": "x"}],
        },
    )
    assert err.status_code == 400


def test_paused_agent_is_refused_and_admin_can_invoke(api):
    admin, sessions, key, as_client, work = api
    admin.post("/v1/agents/veille/pause")
    r = admin.post("/v1/agents/veille/invoke", json={"input": "x", "mode": "async"})
    assert r.status_code == 409 and r.json()["error"] == "agent_paused"
    admin.post("/v1/agents/veille/resume")
    r = admin.post("/v1/agents/veille/invoke", json={"input": "x", "mode": "async",
                                                      "webhook": "http://ailleurs/x"})  # fmt: skip
    assert r.status_code == 202  # l'administrateur n'a pas de liste de webhooks


def test_transcript():
    from garnison_core.invoke_api import transcript

    assert transcript([{"role": "user", "content": "salut"}]) == "salut"
    parts = [{"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "image"}]}]
    assert transcript(parts) == "a"
    assert transcript([{"role": "system", "content": "x"}]) == ""
