import json
import os
from pathlib import Path

import pytest
import yaml
from garnison_cli import main as cli
from garnison_cli.client import GarnisonClient
from typer.testing import CliRunner

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
runner = CliRunner()


@pytest.fixture
def gsn(make_client, monkeypatch, tmp_path):
    """Lance la CLI contre l'API en mémoire (base de test)."""
    monkeypatch.setenv("GARNISON_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("GARNISON_URL", "http://test")
    monkeypatch.setenv("GARNISON_TOKEN", "t" * 32)
    monkeypatch.setattr(
        cli, "client_factory", lambda ctx: GarnisonClient(ctx, http=make_client(token=None))
    )

    def run(*args, input=None):
        return runner.invoke(cli.app, list(args), input=input)

    return run


def test_apply_then_get_agents(gsn):
    """Critère de l'étape 4 : `gsn apply -f` puis `gsn get agents` affiche l'agent et son statut."""
    r = gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    assert r.exit_code == 0, r.output
    assert "tool/prometheus created" in r.output
    assert "secret/anthropic-key created" in r.output
    assert "agent/sentinelle created" in r.output
    r = gsn("get", "agents")
    assert r.exit_code == 0, r.output
    header, row = r.output.strip().splitlines()
    assert header.split()[:3] == ["NOM", "MODÈLE", "STATUT"]
    assert row.split()[:5] == ["sentinelle", "anthropic/claude-haiku-5-5", "pending", "A", "0"]


def test_apply_is_idempotent_and_detects_changes(gsn, tmp_path):
    src = (EXAMPLES / "01-sentinelle-homelab.yaml").read_text()
    f = tmp_path / "a.yaml"
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "sentinelle.md").write_text("v1")
    f.write_text(src)
    gsn("apply", "-f", str(f))
    assert "agent/sentinelle unchanged" in gsn("apply", "-f", str(f)).output
    (tmp_path / "prompts" / "sentinelle.md").write_text("v2")
    assert "agent/sentinelle configured" in gsn("apply", "-f", str(f)).output


def test_apply_inlines_prompt_file(gsn):
    gsn("apply", "-f", str(EXAMPLES / "02-support-triage.yaml"))
    r = gsn("get", "agent", "support-triage", "-o", "json")
    prompt = json.loads(r.output)["spec"]["prompt"]
    assert prompt["file"] is None
    assert prompt["text"] == (EXAMPLES / "prompts" / "triage.md").read_text()


def test_apply_dry_run(gsn):
    r = gsn("apply", "-f", str(EXAMPLES / "03-policy-prod.yaml"), "--dry-run")
    assert "policy/garde-fous-prod created (dry run)" in r.output
    assert "Aucune ressource" in gsn("get", "policies").output


def test_apply_invalid_sends_nothing(gsn, tmp_path):
    f = tmp_path / "bad.yaml"
    f.write_text("apiVersion: garnison.dev/v1\nkind: Agnet\nmetadata:\n  name: x\n")
    r = gsn("apply", "-f", str(f))
    assert r.exit_code == 1
    assert "rien n'a été envoyé" in r.output


def test_get_tables_for_each_kind(gsn):
    gsn("apply", "-f", str(EXAMPLES))
    tools = gsn("get", "tools").output
    assert "prometheus" in tools and "http://mcp-prometheus:8000/mcp" in tools
    assert "http://zendesk-mcp:8080/mcp" in tools
    assert "store" in gsn("get", "secrets").output
    assert "env=prod" in gsn("get", "pol").output
    wide = gsn("get", "agents", "-o", "wide").output
    assert "LABELS" in wide and "team=support" in wide


def test_get_selector_and_name_forms(gsn):
    gsn("apply", "-f", str(EXAMPLES))
    out = gsn("get", "agents", "-l", "team=homelab").output
    assert "sentinelle" in out and "support-triage" not in out
    assert "sentinelle" in gsn("get", "agent/sentinelle").output
    data = yaml.safe_load(gsn("get", "agents", "-o", "yaml").output)
    assert data["kind"] == "AgentList" and len(data["items"]) == 3


def test_describe(gsn):
    gsn("apply", "-f", str(EXAMPLES / "02-support-triage.yaml"))
    r = gsn("describe", "agent", "support-triage")
    assert r.exit_code == 0, r.output
    assert "Phase:    pending" in r.output
    assert "maxCostPerDay: 5 EUR" in r.output
    assert "team=support" in r.output
    # Prompt multiligne rendu en bloc lisible
    assert "text: |" in r.output
    assert "    Tu tries les nouveaux tickets du support." in r.output


def test_delete_by_name_and_by_file(gsn):
    gsn("apply", "-f", str(EXAMPLES / "02-support-triage.yaml"))
    r = gsn("delete", "secret", "slack-token", "zendesk-token")
    assert r.exit_code == 0
    assert "secret/slack-token deleted" in r.output
    r = gsn("delete", "-f", str(EXAMPLES / "02-support-triage.yaml"))
    assert r.exit_code == 1  # deux secrets déjà supprimés
    assert "agent/support-triage deleted" in r.output
    assert "secret/slack-token introuvable" in r.output
    assert "Aucune ressource" in gsn("get", "agents").output


def test_not_found_and_unknown_kind(gsn):
    r = gsn("get", "agent", "fantome")
    assert r.exit_code == 1 and "introuvable" in r.output
    r = gsn("get", "robots")
    assert r.exit_code == 1 and "Type de ressource inconnu" in r.output


def test_bad_token_gives_hint(gsn, monkeypatch):
    monkeypatch.setenv("GARNISON_TOKEN", "x" * 32)
    r = gsn("get", "agents")
    assert r.exit_code == 1
    assert "jeton" in r.output.lower()


# --- Contextes (sans serveur) ----------------------------------------------------------


@pytest.fixture
def cfg(monkeypatch, tmp_path):
    path = tmp_path / "garnison" / "config"
    monkeypatch.setenv("GARNISON_CONFIG", str(path))
    monkeypatch.delenv("GARNISON_URL", raising=False)
    monkeypatch.delenv("GARNISON_TOKEN", raising=False)
    return path


def test_contexts_lifecycle(cfg):
    r = runner.invoke(cli.app, ["get", "agents"])
    assert r.exit_code == 1 and "Aucun contexte" in r.output
    r = runner.invoke(
        cli.app, ["config", "set-context", "moses", "--url", "http://m:8740/", "--token", "a" * 32]
    )
    assert r.exit_code == 0 and "(courant)" in r.output
    assert oct(os.stat(cfg).st_mode & 0o777) == "0o600"
    runner.invoke(
        cli.app, ["config", "set-context", "samson", "--url", "http://s:8740", "--token", "b" * 32]
    )
    out = runner.invoke(cli.app, ["config", "get-contexts"]).output
    assert "*  moses" in out and "   samson" in out
    runner.invoke(cli.app, ["config", "use-context", "samson"])
    assert runner.invoke(cli.app, ["config", "current-context"]).output.startswith(
        "samson  http://s:8740"
    )
    assert runner.invoke(cli.app, ["-c", "moses", "config", "current-context"]).output.startswith(
        "moses"
    )
    runner.invoke(cli.app, ["config", "delete-context", "samson"])
    assert runner.invoke(cli.app, ["config", "current-context"]).output.startswith("moses")
    assert "token" not in runner.invoke(cli.app, ["config", "get-contexts"]).output


def test_unreachable_server(cfg):
    runner.invoke(
        cli.app, ["config", "set-context", "x", "--url", "http://127.0.0.1:9", "--token", "a" * 32]
    )
    r = runner.invoke(cli.app, ["get", "agents"])
    assert r.exit_code == 1 and "injoignable" in r.output


# --- Runs -------------------------------------------------------------------------------


def _fake_worker(make_client, engine, agent, output="RAS", status="succeeded"):
    """Joue le rôle du conteneur d'agent : prend le run et le termine."""
    from garnison_core import runs as R
    from garnison_core.db import make_sessionmaker

    with make_sessionmaker(engine)() as s:
        tok = R.issue_agent_token(s, agent)
        s.commit()
    c = make_client(token=None)
    c.headers["Authorization"] = f"Bearer {tok}"
    job = c.post("/v1/agent/runs/next").json()
    rid = job["run"]["id"]
    c.post(
        f"/v1/agent/runs/{rid}/events",
        json={"events": [{"type": "tool.call", "message": "Appel de `prometheus__targets` {}"}]},
    )
    c.post(
        f"/v1/agent/runs/{rid}/finish",
        json={
            "status": status,
            "output": output,
            "error": None if status == "succeeded" else "boom",
            "usage": {"inputTokens": 1200, "outputTokens": 300, "toolCalls": 1},
        },
    )
    return rid


def test_run_get_runs_and_logs(gsn, make_client, engine):
    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    r = gsn("run", "sentinelle", "-i", "Juste les alertes.")
    assert r.exit_code == 0 and "créé pour agent/sentinelle (queued)" in r.output
    assert "queued" in gsn("get", "runs").output
    rid = _fake_worker(make_client, engine, "sentinelle", output="Verdict : RAS")
    out = gsn("get", "runs").output
    header, row = out.strip().splitlines()
    assert header.split()[:4] == ["RUN", "AGENT", "DÉCLENCHEUR", "STATUT"]
    assert row.split()[:4] == [f"#{rid}", "sentinelle", "manuel", "succeeded"]
    assert "1500" in row
    logs = gsn("logs", "sentinelle").output
    assert "Appel de `prometheus__targets`" in logs
    assert f"run #{rid} succeeded" in logs and "Verdict : RAS" in logs
    assert "Verdict : RAS" in gsn("logs", f"#{rid}").output
    data = json.loads(gsn("get", "runs", "-o", "json").output)
    assert data["items"][0]["input"] == "Juste les alertes."


def test_run_follow_reports_failure(gsn, make_client, engine, monkeypatch):
    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    # le « worker » finit le run pendant le suivi
    from garnison_cli import main as m

    original = m._follow

    def follow_after_worker(c, run_id, follow, poll=0.01):
        _fake_worker(make_client, engine, "sentinelle", status="failed")
        return original(c, run_id, follow, poll=0.01)

    monkeypatch.setattr(m, "_follow", follow_after_worker)
    r = gsn("run", "sentinelle", "-f")
    assert r.exit_code == 1
    assert "failed" in r.output and "boom" in r.output


def test_logs_without_runs_and_cancel(gsn):
    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    r = gsn("logs", "sentinelle")
    assert r.exit_code == 1 and "Aucun run" in r.output
    created = gsn("run", "sentinelle").output
    rid = created.split("#")[1].split()[0]
    assert f"run #{rid} cancelled" in gsn("cancel", rid).output


def test_pause_resume_and_cost_column(gsn):
    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    header = gsn("get", "agents").output.splitlines()[0]
    assert "COÛT/JOUR" in header
    assert "0 € / 1,00 €" in gsn("get", "agents").output
    assert "agent/sentinelle paused" in gsn("pause", "sentinelle").output
    assert "paused" in gsn("get", "agents").output
    assert "agent/sentinelle pending" in gsn("resume", "sentinelle").output
    out = gsn("describe", "agent", "sentinelle").output
    assert "Budget du jour:" in out and "Plafond:  1,00 € (défaut)" in out


def test_describe_effective_and_calls(gsn, engine):
    from garnison_core.db import ToolCallRow, make_sessionmaker

    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    out = gsn("describe", "agent", "sentinelle").output
    assert "Droits effectifs:" in out
    assert "prometheus     alerts, query, query_range, targets" in out
    assert "Réseau:     restricted — autorisé" in out
    from datetime import UTC, datetime

    with make_sessionmaker(engine)() as s:
        s.add(
            ToolCallRow(
                ts=datetime.now(UTC),
                agent="sentinelle",
                run_id=None,
                tool="gitea",
                action="get_me",
                allowed=False,
                http_status=400,
                reason="Authorization",
            )
        )
        s.commit()
    out = gsn("calls", "--denied").output
    assert "gitea.get_me" in out and "refusé (Authorization)" in out


def test_secret_commands(gsn, monkeypatch, tmp_path):
    monkeypatch.setenv("GARNISON_MASTER_KEY_FILE", str(tmp_path / "master.key"))
    monkeypatch.setenv("GARNISON_MCP_SECRETS_DIR", str(tmp_path / "s"))
    r = gsn("secret", "create", "gitea-token", "--stdin", input="valeur-secrete-1234\n")
    assert r.exit_code == 0, r.output
    assert "créé (version 1)" in r.output and "valeur-secrete" not in r.output
    monkeypatch.setenv("NOUVELLE", "valeur-secrete-5678")
    assert (
        "renouvelé (version 2)"
        in gsn("secret", "rotate", "gitea-token", "--from-env", "NOUVELLE").output
    )
    out = gsn("secret", "list").output
    assert "gitea-token" in out and "store" in out and "v2" in out and "valeur-secrete" not in out
    r = gsn("secret", "rotate", "absent", "--stdin", input="abcdefgh\n")
    assert r.exit_code == 1


def test_audit_commands(gsn):
    gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml"))
    gsn("pause", "sentinelle")
    out = gsn("audit", "sentinelle").output
    assert "resource.apply" in out and "agent.pause" in out and "--- 2 événement(s)" in out
    csv_out = gsn("audit", "sentinelle", "-o", "csv").output
    assert csv_out.splitlines()[0].startswith("id,ts,actor,agent,kind")
    assert "Chaîne intacte" in gsn("audit", "verify").output


def test_history_diff_rollback_commands(gsn, tmp_path):
    f = tmp_path / "a.yaml"
    base = (
        "apiVersion: garnison.dev/v1\nkind: Agent\nmetadata: {name: veille}\n"
        'spec:\n  model: {provider: ollama, name: m}\n  prompt: {text: "%s"}\n'
    )
    f.write_text(base % "Bon prompt")
    gsn("apply", "-f", str(f))
    f.write_text(base % "Prompt dégradé")
    gsn("apply", "-f", str(f))
    out = gsn("history", "veille").output
    assert "prompt.text" in out and "création" in out
    d = gsn("diff", "veille", "1", "2").output
    assert "-    text: Bon prompt" in d and "+    text: Prompt dégradé" in d
    assert (
        "restauré depuis la révision 1 → révision 3"
        in gsn("rollback", "veille", "--to", "1").output
    )
    assert "Aucune différence" in gsn("diff", "veille", "1", "3").output


def test_set_model_and_bench(gsn, tmp_path):
    """Étapes 30-31 : gsn set model, puis gsn bench (sans attendre) avec export JSON."""
    assert gsn("apply", "-f", str(EXAMPLES / "01-sentinelle-homelab.yaml")).exit_code == 0
    r = gsn("set", "model", "sentinelle", "ollama/qwen2.5:3b")
    assert r.exit_code == 0 and "au lieu de anthropic/claude-haiku-5-5" in r.output, r.output
    assert "ollama/qwen2.5:3b" in gsn("get", "agents").output
    assert "modèle du manifeste" in gsn("set", "model", "sentinelle", "--reset").output
    assert gsn("set", "model", "sentinelle").exit_code != 0
    task = tmp_path / "tache.yaml"
    task.write_text("input: Combien de cibles ?\nexpect:\n  contains: [prometheus]\n")
    out = tmp_path / "res.json"
    r = gsn("bench", "sentinelle", "--models", "ollama/qwen2.5:3b,anthropic/claude-sonnet-5-5",
            "--task", str(task), "--no-wait", "--json", str(out))  # fmt: skip
    assert r.exit_code == 0 and "2 run(s) en file" in r.output, r.output
    data = json.loads(out.read_text())
    assert [x["model"] for x in data["results"]] == [
        "ollama/qwen2.5:3b",
        "anthropic/claude-sonnet-5-5",
    ]
