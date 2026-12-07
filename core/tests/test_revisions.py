"""Étape 25 : versions des agents."""

YAML = {"Content-Type": "application/yaml"}
AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata: {{name: veille}}
spec:
  model: {{provider: ollama, name: m}}
  prompt: {{text: "{prompt}"}}
  limits: {{maxCostPerDay: {cost} EUR}}
"""


def apply(c, prompt="Résume les alertes en 5 lignes.", cost="0.50", headers=None):
    r = c.post(
        "/v1/apply",
        content=AGENT.format(prompt=prompt, cost=cost),
        headers={**YAML, **(headers or {})},
    )
    assert r.status_code == 200, r.text
    return r.json()["results"][0]


def test_history_diff_and_rollback(make_client):
    """Critère : un prompt dégradé se restaure en une commande, le diff montre le changement."""
    admin = make_client()
    apply(admin)
    apply(admin, prompt="Fais ce que tu veux.")  # prompt dégradé
    assert apply(admin, prompt="Fais ce que tu veux.")["action"] == "unchanged"  # pas de révision
    hist = admin.get("/v1/agents/veille/revisions").json()["items"]
    assert [h["revision"] for h in hist] == [2, 1]
    assert hist[0]["changes"] == ["spec.prompt.text"] and hist[1]["changes"] == ["création"]
    r = admin.post("/v1/agents/veille/rollback", json={"to": 1}).json()
    assert r == {"agent": "veille", "action": "configured", "generation": 3, "restored": 1}
    agent = admin.get("/v1/agents/veille").json()
    assert agent["manifest"]["spec"]["prompt"]["text"] == "Résume les alertes en 5 lignes."
    hist = admin.get("/v1/agents/veille/revisions").json()["items"]
    assert hist[0]["note"] == "retour à la révision 1" and hist[0]["changes"] == [
        "spec.prompt.text"
    ]
    assert (
        admin.get("/v1/agents/veille/revisions/3").json()["manifest"]
        == (admin.get("/v1/agents/veille/revisions/1").json()["manifest"])
    )
    kinds = [e["kind"] for e in admin.get("/v1/audit", params={"agent": "veille"}).json()["items"]]
    assert "agent.rollback" in kinds
    # déjà identique : rien à faire
    assert admin.post("/v1/agents/veille/rollback", json={"to": 3}).json()["action"] == "unchanged"


def test_actor_numbering_and_errors(make_client):
    admin = make_client()
    apply(admin)
    apply(admin, cost="0.80", headers={"X-Garnison-Actor": "mcp:claude"})
    hist = admin.get("/v1/agents/veille/revisions").json()["items"]
    assert hist[0]["actor"] == "mcp:claude" and hist[0]["changes"] == ["spec.limits.maxCostPerDay"]
    assert hist[1]["actor"] == "admin"
    # supprimé puis recréé : l'historique survit et la numérotation continue
    admin.delete("/v1/agents/veille")
    assert apply(admin)["generation"] == 3
    assert [h["revision"] for h in admin.get("/v1/agents/veille/revisions").json()["items"]] == [
        3,
        2,
        1,
    ]
    assert admin.post("/v1/agents/veille/rollback", json={"to": 9}).status_code == 400
    assert admin.get("/v1/agents/veille/revisions/9").status_code == 404
    assert admin.get("/v1/agents/inconnu/revisions").status_code == 404
