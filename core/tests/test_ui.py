"""Étape 16 : session du tableau de bord, CSRF, carte des accès, fichiers de l'interface."""

import time

from garnison_core import ui

from conftest import TOKEN

YAML = {"Content-Type": "application/yaml"}


def test_session_cookie_and_csrf(make_client):
    browser = make_client(token=None)
    assert browser.get("/v1/agents").status_code == 401
    assert browser.post("/v1/session", json={"token": "faux"}).status_code == 401
    r = browser.post("/v1/session", json={"token": TOKEN})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=43200" in cookie
    assert browser.get("/v1/session").json() == {"authenticated": True}
    assert browser.get("/v1/agents").status_code == 200
    # modification sans l'en-tête de l'interface : refusée (CSRF)
    r = browser.post("/v1/agents/pause-all")
    assert r.status_code == 403 and r.json()["error"] == "csrf"
    assert browser.post("/v1/agents/pause-all", headers={"X-Garnison-UI": "1"}).status_code == 200
    browser.delete("/v1/session")
    assert browser.get("/v1/agents").status_code == 401


def test_session_expires_and_is_bound_to_admin_token():
    old = ui.make_session(TOKEN, now=time.time() - ui.SESSION_S - 1)

    class Req:
        def __init__(self, value):
            self.cookies = {ui.COOKIE: value}

    assert not ui.session_ok(Req(old), TOKEN)
    fresh = ui.make_session(TOKEN)
    assert ui.session_ok(Req(fresh), TOKEN)
    assert not ui.session_ok(Req(fresh), "autre-jeton")  # jeton admin changé : sessions closes
    tampered = fresh[:-1] + ("1" if fresh[-1] == "0" else "0")  # toujours un caractère différent
    assert not ui.session_ok(Req(tampered), TOKEN)


def test_access_map(make_client):
    admin = make_client()
    docs = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata: {name: messagerie}
spec: {type: mcp, transport: http, url: "http://m:8000/mcp"}
---
apiVersion: garnison.dev/v1
kind: Agent
metadata: {name: messager}
spec:
  model: {provider: ollama, name: m}
  prompt: {text: go}
  tools:
    - ref: messagerie
      actions: [send_message, list_messages]
  approval: {required_for: [send_message]}
"""
    assert admin.post("/v1/apply", content=docs, headers=YAML).status_code == 200
    m = admin.get("/v1/access-map").json()
    assert [a["name"] for a in m["agents"]] == ["messager"]
    (tool,) = m["tools"]
    assert tool["name"] == "messagerie" and tool["managed"] is False and tool["server"] == "m:8000"
    assert m["agents"][0]["risk"] == "A"
    (link,) = m["links"]
    assert link["allowed"] == ["list_messages"] and link["approval"] == ["send_message"]
    assert link["kinds"] == {"list_messages": "read", "send_message": "write"}


def test_ui_files_and_spa_fallback(make_client, monkeypatch, tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>garnison</html>")
    (tmp_path / "assets" / "app-123.js").write_text("console.log(1)")
    monkeypatch.setenv("GARNISON_UI_DIR", str(tmp_path))
    c = make_client(token=None)
    assert c.get("/", follow_redirects=False).headers["location"] == "/ui/"
    r = c.get("/ui/assets/app-123.js")
    assert r.text == "console.log(1)" and "immutable" in r.headers["cache-control"]
    assert c.get("/ui/agents/sentinelle").text == "<html>garnison</html>"  # route du client
    for evil in ("/ui/..%2F..%2F..%2Fetc%2Fpasswd", "/ui/../../etc/passwd"):
        assert "root:" not in c.get(evil).text  # pas de sortie du dossier
    monkeypatch.setenv("GARNISON_UI_DIR", str(tmp_path / "absent"))
    assert c.get("/ui/").json()["error"] == "ui_missing"
