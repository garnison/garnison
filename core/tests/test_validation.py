from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from textwrap import dedent

import pytest
from garnison_core.models import Agent, Policy, Secret, Tool
from garnison_core.validation import validate_paths, validate_text

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"

AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: veille
spec:
  model:
    provider: ollama
    name: qwen3:8b
  prompt:
    text: Fais la veille.
"""


def check(text: str, tmp_path: Path | None = None):
    return validate_text(dedent(text), "test.yaml", tmp_path)


def only_error(report):
    assert len(report.errors) == 1, [i.format() for i in report.issues]
    return report.errors[0]


# --- Exemples ----------------------------------------------------------------------


def test_examples_are_valid_without_warnings():
    report = validate_paths([EXAMPLES])
    assert report.ok, [i.format() for i in report.issues]
    assert report.warnings == []
    kinds = sorted(r.kind for r in report.resources)
    assert kinds == ["Agent"] * 3 + ["Policy"] + ["Secret"] * 4 + ["Tool"] * 6


def test_support_triage_values_are_parsed():
    report = validate_paths([EXAMPLES / "02-support-triage.yaml"])
    agent = next(r for r in report.resources if isinstance(r, Agent))
    assert agent.spec.limits.maxCostPerDay.amount == Decimal("5")
    assert agent.spec.limits.maxCostPerDay.currency == "EUR"
    assert agent.spec.limits.timeout == timedelta(minutes=15)
    assert agent.spec.runtime.memory == 512 * 1024**2
    assert agent.spec.runtime.cpu == 0.5
    assert agent.spec.approval.required_for == ["post_message"]
    dumped = agent.model_dump(mode="json")
    assert dumped["spec"]["limits"]["maxCostPerDay"] == "5 EUR"
    assert dumped["spec"]["limits"]["timeout"] == "15m"
    assert dumped["spec"]["runtime"]["memory"] == "512Mi"


def test_minimal_agent_gets_defaults():
    report = check(AGENT)
    assert report.ok
    agent = report.resources[0]
    assert agent.spec.runtime.network == "restricted"
    assert agent.spec.checkpoint.every == "tool_call"
    assert agent.spec.tools == []


# --- Erreurs structurelles ---------------------------------------------------------


def test_unknown_field_suggests_closest_name_with_line():
    err = only_error(check(AGENT.replace("  prompt:", "  promt:")))
    assert err.path == "spec.promt"
    assert err.line == 9
    assert "Voulais-tu dire `prompt`" in err.hint or "prompt" in err.hint


def test_missing_required_field_points_to_parent():
    report = check(AGENT.replace("    name: qwen3:8b\n", ""))
    err = only_error(report)
    assert err.path == "spec.model.name"
    assert err.line == 6
    assert "requis" in err.message


def test_literal_error_lists_values_and_suggests():
    err = only_error(check(AGENT.replace("provider: ollama", "provider: olama")))
    assert err.path == "spec.model.provider"
    assert "`ollama`" in err.hint
    assert "vllm" in err.hint


def test_invalid_name_proposes_a_fix():
    err = only_error(check(AGENT.replace("name: veille", "name: Ma_Veille")))
    assert err.path == "metadata.name"
    assert "`ma-veille`" in err.hint


@pytest.mark.parametrize(
    ("field", "value", "needle"),
    [
        ("timeout", "15", "unité"),
        ("timeout", "15 minutes", "invalide"),
        ("maxCostPerDay", "5", "devise"),
        ("maxCostPerDay", "5 GBP", "Devise non prise en charge"),
        ("maxTokensPerRun", "0", "> 0"),
    ],
)
def test_limits_errors(field, value, needle):
    text = AGENT + f"  limits:\n    {field}: {value}\n"
    err = only_error(check(text))
    assert err.path == f"spec.limits.{field}"
    assert needle in err.message


@pytest.mark.parametrize(
    ("schedule", "needle"),
    [('"*/10 * * *"', "5"), ('"61 * * * *"', "minute"), ('"0 7 * 13 *"', "mois")],
)
def test_cron_errors(schedule, needle):
    err = only_error(check(AGENT + f"  trigger:\n    schedule: {schedule}\n"))
    assert err.path == "spec.trigger.schedule"
    assert needle in err.message


def test_memory_ambiguous_unit():
    err = only_error(check(AGENT + "  runtime:\n    memory: 512M\n"))
    assert "Mi" in err.hint


def test_wrong_api_version_and_unknown_kind():
    err = only_error(check(AGENT.replace("garnison.dev/v1", "garnison.dev/v2")))
    assert err.path == "apiVersion"
    err = only_error(check(AGENT.replace("kind: Agent", "kind: Agnet")))
    assert "`Agent`" in err.hint


def test_yaml_syntax_error_has_line():
    err = only_error(check("apiVersion: garnison.dev/v1\nkind: Agent\nmetadata:\n  name: [x\n"))
    assert "YAML invalide" in err.message
    assert err.line is not None


def test_duplicate_key_is_refused():
    err = only_error(check(AGENT + "  prompt:\n    text: bis\n"))
    assert "deux fois" in err.message
    assert err.line == 11


def test_multi_document_lines_are_per_document():
    text = (
        AGENT
        + "---\n"
        + AGENT.replace("name: veille", "name: veille-2").replace(
            "provider: ollama", "provider: nope"
        )
    )
    err = only_error(check(text))
    assert err.line == 7 + 11  # ligne 7 du second document, qui commence ligne 12


# --- Contrôles sémantiques ---------------------------------------------------------


def test_cloud_provider_requires_secret_ref():
    text = AGENT.replace("provider: ollama", "provider: anthropic")
    err = only_error(check(text))
    assert "secretRef" in err.hint


def test_prompt_needs_exactly_one_source():
    text = AGENT.replace("    text: Fais la veille.\n", "    text: a\n    file: b.md\n")
    assert "un seul des deux" in only_error(check(text)).message


def test_prompt_file_must_exist(tmp_path):
    text = AGENT.replace("text: Fais la veille.", "file: ./prompts/absent.md")
    err = only_error(check(text, tmp_path))
    assert err.path == "spec.prompt.file"
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "absent.md").write_text("ok")
    assert check(text, tmp_path).ok


def test_approval_action_must_be_granted():
    text = AGENT + (
        "  tools:\n    - ref: slack-mcp\n      actions: [post_message]\n"
        "  approval:\n    required_for: [post_mesage]\n"
    )
    report = check(text)
    err = only_error(report)
    assert err.path == "spec.approval.required_for[0]"
    assert "`post_message`" in err.hint


def test_duplicate_tool_grant():
    text = AGENT + (
        "  tools:\n    - ref: a\n      actions: [x]\n    - ref: a\n      actions: [y]\n"
    )
    assert "deux fois" in only_error(check(text)).message


def test_network_none_with_tools_warns():
    text = AGENT + "  runtime:\n    network: none\n  tools:\n    - ref: a\n      actions: [x]\n"
    report = check(text)
    assert report.ok
    assert any("network: none" in w.message for w in report.warnings)


def test_missing_references_are_warnings():
    text = AGENT + "  tools:\n    - ref: inconnu\n      actions: [x]\n"
    report = check(text)
    assert report.ok
    assert any("Tool `inconnu` introuvable" in w.message for w in report.warnings)


def test_duplicate_resource_name():
    report = check(AGENT + "---\n" + AGENT)
    assert "déjà défini" in only_error(report).message


TOOL = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: fs
spec:
  type: mcp
  transport: {transport}
  allowedAgents:
    selector: {{ team: a }}
"""


def test_tool_transport_requirements():
    assert "`url`" in only_error(check(TOOL.format(transport="http"))).message
    assert "`command`" in only_error(check(TOOL.format(transport="stdio"))).message
    ok = TOOL.format(transport="stdio") + '  command: ["mcp-fs"]\n'
    report = check(ok)
    assert report.ok and isinstance(report.resources[0], Tool)


def test_tool_type_openapi_not_yet_supported():
    text = TOOL.format(transport="http").replace("type: mcp", "type: openapi")
    assert only_error(check(text)).path == "spec.type"


SECRET = """\
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: cle
spec:
  source:
"""


def test_secret_sources():
    assert check(SECRET + "    env: CLE\n").ok
    assert isinstance(check(SECRET + "    file: ~/cle\n").resources[0], Secret)
    err = only_error(check(SECRET + "    value: sk-123\n"))
    assert "interdite" in err.message and err.line == 7
    assert "un seul" in only_error(check(SECRET + "    env: A\n    file: b\n")).message


POLICY = """\
apiVersion: garnison.dev/v1
kind: Policy
metadata:
  name: p
spec:
  selector: { env: prod }
"""


def test_policy_rules():
    report = check(POLICY + "  models:\n    allow: [ollama/*, anthropic/claude-*]\n")
    assert report.ok and isinstance(report.resources[0], Policy)
    assert "Motif" in only_error(check(POLICY + "  models:\n    allow: [ollama]\n")).message
    assert "inconnu" in only_error(check(POLICY + "  models:\n    allow: [mistral/x]\n")).message
    assert any("ne restreint rien" in w.message for w in check(POLICY).warnings)
    err = only_error(check(POLICY + "  network: [restricted, fermé]\n"))
    assert err.path == "spec.network[1]"


def test_paths_errors(tmp_path):
    report = validate_paths([tmp_path / "absent.yaml", tmp_path])
    messages = [i.message for i in report.errors]
    assert "Fichier introuvable." in messages
    assert "Aucun fichier .yaml dans ce dossier." in messages


def test_invalid_name_suggestion_strips_accents():
    err = only_error(check(AGENT.replace("name: veille", "name: Fermé")))
    assert "`ferme`" in err.hint
