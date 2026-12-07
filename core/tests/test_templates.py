"""Étape 33 : catalogue de templates (fiche, réglages, installation, vérification CI)."""

from pathlib import Path

import pytest
from garnison_core import templates as T
from typer.testing import CliRunner

from .test_runs import setup  # noqa: F401 - fixture partagée

ROOT = Path(__file__).resolve().parents[2] / "templates"


def test_every_template_is_valid():
    items = T.catalog(ROOT)
    assert [t.name for t in items] == [
        "courrier", "lecteur-dossier", "messager-approbation", "resumeur-local",
        "sentinelle-prometheus", "veille-gitea",
    ]  # fmt: skip
    for t in items:
        report = T.validate(t)
        assert report.ok, (t.name, [i.format() for i in report.errors])
        assert any(k == "Agent" for k, _ in t.resources), t.name
        assert f"gsn template install {t.name}" in t.readme


def _write(tmp: Path, meta: str, manifests: str, readme: str | None = "# x\n") -> Path:
    d = tmp / "essai"
    d.mkdir(exist_ok=True)
    (d / "template.yaml").write_text(meta)
    (d / "manifests.yaml").write_text(manifests)
    if readme is not None:
        (d / "README.md").write_text(readme)
    return d


META = """name: essai
title: Essai
summary: Un essai.
category: Test
params:
  - name: URL
    label: URL
    required: true
"""
MANIFESTS = """apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: essai
  description: "{{ URL }}"
spec:
  model: { provider: ollama, name: qwen3.5:4b }
  prompt: { text: "Bonjour" }
"""


def test_render_escapes_and_requires(tmp_path):
    t = T.load(_write(tmp_path, META, MANIFESTS))
    with pytest.raises(T.TemplateError, match="obligatoire manquant : URL"):
        T.render(t, {})
    with pytest.raises(T.TemplateError, match="inconnu"):
        T.render(t, {"URL": "x", "AUTRE": "y"})
    out = T.render(t, {"URL": 'a "b" \\ c\nd'})
    import yaml

    assert yaml.safe_load(out)["metadata"]["description"] == 'a "b" \\ c\nd'


@pytest.mark.parametrize(
    ("meta", "manifests", "readme", "err"),
    [
        (META.replace("name: essai", "name: autre"), MANIFESTS, "# x", "nom du dossier"),
        (META.replace("summary: Un essai.\n", ""), MANIFESTS, "# x", "summary"),
        (META, MANIFESTS, None, "README.md manquant"),
        (META, MANIFESTS.replace("{{ URL }}", "{{ HOTE }}"), "# x", "non déclaré"),
        (META, MANIFESTS.replace("{{ URL }}", "fixe"), "# x", "inutilisé"),
    ],
)
def test_bad_templates_are_refused(tmp_path, meta, manifests, readme, err):
    with pytest.raises(T.TemplateError, match=err):
        T.load(_write(tmp_path, meta, manifests, readme))


def test_cli_check_for_ci(tmp_path):
    from garnison_cli.main import app

    runner = CliRunner()
    ok = runner.invoke(app, ["template", "check", str(ROOT)])
    assert ok.exit_code == 0, ok.output
    assert "6 template(s) valide(s)" in ok.output
    bad = _write(tmp_path, META, MANIFESTS.replace("qwen3.5:4b", "qwen3.5:4b }\n  nope: 1 #"))
    ko = runner.invoke(app, ["template", "check", str(bad)])
    assert ko.exit_code == 1


def test_list_and_install_through_api(setup, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GARNISON_TEMPLATES_DIR", str(ROOT))
    admin, *_ = setup
    items = {t["name"]: t for t in admin.get("/v1/templates").json()["items"]}
    assert len(items) == 6 and not items["resumeur-local"]["installed"]
    assert items["veille-gitea"]["missingSecrets"] == ["anthropic-key", "gitea-token"]
    assert "MAIL_USER" in [p["name"] for p in items["courrier"]["params"]]

    dry = admin.post("/v1/templates/resumeur-local/install", json={"dryRun": True}).json()
    assert dry["dryRun"] and not dry["installed"]
    r = admin.post("/v1/templates/resumeur-local/install", json={})
    assert r.status_code == 200, r.text
    assert r.json()["installed"] and r.json()["results"][0]["action"] == "created"
    again = admin.post("/v1/templates/resumeur-local/install", json={}).json()
    assert again["results"][0]["action"] == "unchanged"
    assert admin.get("/v1/agents/resumeur-local").status_code == 200
    audit = admin.get("/v1/audit", params={"kind": "template.installed"}).json()["items"]
    assert audit and audit[-1]["target"] == "template/resumeur-local"

    bad = admin.post("/v1/templates/veille-gitea/install", json={"params": {"GITEA_HOST": ""}})
    assert bad.status_code == 400 and "GITEA_HOST" in bad.json()["message"]
    ok = admin.post("/v1/templates/veille-gitea/install",
                    json={"params": {"GITEA_HOST": "https://git.example.org"}})  # fmt: skip
    assert ok.status_code == 200, ok.text
    tool = admin.get("/v1/tools/gitea").json()
    assert tool["manifest"]["spec"]["env"]["GITEA_HOST"] == "https://git.example.org"
    assert ok.json()["missingSecrets"] == ["anthropic-key", "gitea-token"]
    assert admin.post("/v1/templates/inconnu/install", json={}).status_code == 404


def test_install_refuses_to_overwrite_foreign_resources(setup, monkeypatch):  # noqa: F811
    """Un agent `veille` existant (créé à la main) n'est pas écrasé par un template homonyme."""
    monkeypatch.setenv("GARNISON_TEMPLATES_DIR", str(ROOT))
    admin, sessions, apply, *_ = setup
    apply("resumeur-local")  # même nom que le template, créé hors catalogue
    t = {x["name"]: x for x in admin.get("/v1/templates").json()["items"]}["resumeur-local"]
    assert not t["installed"] and t["conflicts"] == ["Agent/resumeur-local"]
    r = admin.post("/v1/templates/resumeur-local/install", json={})
    assert r.status_code == 409 and "Agent/resumeur-local" in r.json()["message"]
    assert (
        admin.get("/v1/agents/resumeur-local").json()["manifest"]["spec"]["prompt"]["text"]
        == "Fais ta tâche."
    )
    ok = admin.post("/v1/templates/resumeur-local/install", json={"force": True}).json()
    assert ok["installed"] and ok["conflicts"] == []
    agent = admin.get("/v1/agents/resumeur-local").json()
    assert agent["labels"]["template"] == "resumeur-local"
    audit = admin.get("/v1/audit", params={"kind": "template.installed"}).json()["items"]
    assert audit[-1]["details"]["forced"] == ["Agent/resumeur-local"]


def test_templates_have_an_english_version(setup, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GARNISON_TEMPLATES_DIR", str(ROOT))
    for t in T.catalog(ROOT):
        assert t.en.get("title") and t.en.get("summary") and t.readme_en, t.name
    admin, *_ = setup
    en = admin.get("/v1/templates", headers={"Accept-Language": "en"}).json()["items"]
    items = {x["name"]: x for x in en}
    assert items["courrier"]["title"] == "Morning mail"
    labels = {p["name"]: p["label"] for p in items["courrier"]["params"]}
    assert labels["MAIL_USER"] == "Mailbox address" and labels["LANGUAGE"] == "Answer language"
    assert items["courrier"]["readme"].startswith("# Morning mail")
    fr_items = admin.get("/v1/templates", headers={"Accept-Language": "fr"}).json()["items"]
    fr = {x["name"]: x for x in fr_items}
    assert fr["courrier"]["title"] == "Courrier du matin"
