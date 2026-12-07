"""Étape 23 : score de risque A à F."""

import pytest
from garnison_core.risk import classify, grade

YAML = {"Content-Type": "application/yaml"}
TOOL = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata: {name: messagerie}
spec:
  type: mcp
  transport: http
  url: http://m:8000/mcp
  secretRef: jeton
---
apiVersion: garnison.dev/v1
kind: Secret
metadata: {name: jeton}
spec: {source: {store: true}}
"""


def agent(actions, gated=(), extra=""):
    approval = f"  approval: {{required_for: [{', '.join(gated)}]}}\n" if gated else ""
    return f"""\
apiVersion: garnison.dev/v1
kind: Agent
metadata: {{name: veille}}
spec:
  model: {{provider: ollama, name: m}}
  prompt: {{text: go}}
  tools:
    - ref: messagerie
      actions: [{", ".join(actions)}]
{approval}{extra}"""


@pytest.mark.parametrize(
    ("action", "kind"),
    [("list_messages", "read"), ("read_message", "read"), ("query", "read"), ("targets", "read"),
     ("directory_tree", "read"), ("send_message", "write"), ("create_draft", "write"),
     ("delete_file", "destructive"), ("repo_remove_branch", "destructive"),
     ("frobnicate", "write")],
)  # fmt: skip
def test_classify(action, kind):
    assert classify(action) == kind


def test_grades():
    assert [grade(p) for p in (0, 9, 10, 19, 20, 34, 35, 54, 55, 79, 80)] == list("AABBCCDDEEF")


def test_removing_an_approval_lowers_the_grade(make_client):
    admin = make_client()
    admin.post("/v1/apply", content=TOOL, headers=YAML)

    def risk():
        return admin.get("/v1/agents/veille").json()["risk"]

    admin.post("/v1/apply", content=TOOL + "---\n" + agent(["list_messages"]), headers=YAML)
    r = risk()
    assert r["grade"] == "A" and r["points"] == 1 + 3  # lecture + secret de l'outil
    admin.post(
        "/v1/apply",
        content=agent(["list_messages", "send_message"], ["send_message"]),
        headers=YAML,
    )
    gated = risk()
    assert gated["grade"] == "A" and gated["points"] == 6
    admin.post("/v1/apply", content=agent(["list_messages", "send_message"]), headers=YAML)
    open_ = risk()
    assert open_["points"] == 12 and open_["grade"] == "B"  # la note baisse
    assert any(
        d["reason"] == "messagerie.send_message écrit ou envoie, sans approbation"
        for d in open_["details"]
    )
    lst = admin.get("/v1/agents").json()["items"][0]
    assert lst["status"]["riskScore"] == "B" and lst["risk"]["points"] == 12


def test_network_schedule_and_budget(make_client):
    admin = make_client()
    admin.post("/v1/apply", content=TOOL, headers=YAML)
    extra = (
        "  runtime: {network: open}\n"
        '  trigger: {schedule: "0 7 * * *"}\n'
        "  limits: {maxCostPerDay: 25 EUR}\n"
    )
    admin.post("/v1/apply", content=agent(["delete_message"], extra=extra), headers=YAML)
    r = admin.get("/v1/agents/veille").json()["risk"]
    cats = {d["category"]: d["points"] for d in r["details"]}
    assert cats == {"outils": 12, "secrets": 3, "réseau": 15, "autonomie": 3, "budget": 10}
    assert r["points"] == 43 and r["grade"] == "D"
    assert r["details"][0]["points"] == 15  # trié du plus lourd au plus léger


def test_policy_denial_improves_the_grade(make_client):
    admin = make_client()
    policy = """\
apiVersion: garnison.dev/v1
kind: Policy
metadata: {name: lecture-seule}
spec:
  tools: {deny: [{ref: messagerie, actions: [send_message]}]}
"""
    admin.post("/v1/apply", content=TOOL + "---\n" + agent(["send_message"]), headers=YAML)
    before = admin.get("/v1/agents/veille").json()["risk"]["points"]
    admin.post("/v1/apply", content=policy, headers=YAML)
    after = admin.get("/v1/agents/veille").json()["risk"]["points"]
    assert before == 11 and after == 0  # l'action refusée ne compte plus, l'outil n'a plus d'accès
