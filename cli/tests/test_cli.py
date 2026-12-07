from garnison_cli.main import app
from garnison_core import __version__
from typer.testing import CliRunner


def test_version_command():
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert f"garnison {__version__}" in result.output


def test_validate_examples_ok():
    from pathlib import Path

    examples = Path(__file__).resolve().parents[2] / "examples"
    result = CliRunner().invoke(app, ["validate", "-f", str(examples)])
    assert result.exit_code == 0, result.output
    assert "14 ressource(s) valide(s), 0 erreur(s)" in result.output


def test_validate_reports_error_and_fails(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("apiVersion: garnison.dev/v1\nkind: Agnet\nmetadata:\n  name: x\n")
    result = CliRunner().invoke(app, ["validate", "-f", str(bad)])
    assert result.exit_code == 1
    assert "Voulais-tu dire `Agent`" in result.output


def test_validate_strict_fails_on_warning(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("apiVersion: garnison.dev/v1\nkind: Policy\nmetadata:\n  name: p\nspec: {}\n")
    assert CliRunner().invoke(app, ["validate", "-f", str(f)]).exit_code == 0
    assert CliRunner().invoke(app, ["validate", "-f", str(f), "--strict"]).exit_code == 1


def test_validate_stdin():
    text = (
        "apiVersion: garnison.dev/v1\nkind: Secret\nmetadata:\n  name: s\n"
        "spec:\n  source:\n    env: S\n"
    )
    result = CliRunner().invoke(app, ["validate", "-f", "-"], input=text)
    assert result.exit_code == 0
    assert "Secret/s" in result.output


def test_eur_format_small_values():
    from garnison_cli.output import eur

    assert eur(0.000035) == "0,000035 €"
    assert eur(0.0026) == "0,0026 €"
    assert eur(0) == "0 €"
    assert eur(1.0) == "1,00 €"
