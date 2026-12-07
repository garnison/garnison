"""API bilingue : Accept-Language choisit la langue des messages ; français = référence."""

from garnison_core import i18n

from .test_runs import setup  # noqa: F401 - fixture partagée


def test_translate_templates_and_fragments():
    assert i18n.translate("Agent `veille` introuvable.", "en") == "Agent `veille` not found."
    assert i18n.translate("Agent `veille` introuvable.", "fr") == "Agent `veille` introuvable."
    assert i18n.tr("Run #{0} introuvable.", 12, lang="en") == "Run #12 not found."
    # texte inconnu : inchangé
    assert i18n.translate("Bonjour Rayan", "en") == "Bonjour Rayan"
    assert i18n.from_header("fr-FR,fr;q=0.9,en;q=0.8") == "fr"
    assert i18n.from_header("de-DE,en;q=0.5") == "en"
    assert i18n.from_header("de") is None


def test_every_catalog_entry_formats():
    for fr in i18n.catalog():
        n = len(set(i18n._SLOT.findall(fr)))
        assert i18n.tr(fr, *range(n), lang="en"), fr


def test_api_errors_follow_accept_language(setup):  # noqa: F811
    admin, *_ = setup
    r = admin.get("/v1/agents/absent", headers={"Accept-Language": "en-GB,en"})
    assert r.status_code == 404 and r.json()["message"] == "Agent `absent` not found."
    r = admin.get("/v1/agents/absent", headers={"Accept-Language": "fr"})
    assert r.json()["message"] == "Agent `absent` introuvable."
    bad = admin.get("/v1/schedule/preview", params={"expr": "0 25 * * *"},
                    headers={"Accept-Language": "en"})  # fmt: skip
    assert (
        bad.json()["message"]
        == 'Cron field "heure" out of range: `0 25 * * *`.'.replace('"heure"', '"hour"')
        or "out of range" in bad.json()["message"]
    )


def test_schedule_and_status_page_in_english(setup, make_client, monkeypatch):  # noqa: F811
    from garnison_core.schedule import describe_en

    assert describe_en("0 8 * * 1-5") == "Monday to Friday at 8:00"
    assert describe_en("*/15 * * * *") == "every 15 minutes"
    assert describe_en("0 6 1 * *") == "on the 1st of the month at 6:00"
    monkeypatch.setenv("GARNISON_STATUS_CACHE_S", "0")
    admin, *_ = setup
    en = {"Accept-Language": "en"}
    p = admin.get("/v1/schedule/preview", params={"expr": "30 7 * * *"}, headers=en).json()
    assert p["description"] == "every day at 7:30"
    anon = make_client(token=None)
    page = anon.get("/status", headers=en).text
    assert 'lang="en"' in page and "Agent status" in page and "No published agent." in page
    page_fr = anon.get("/status", headers={"Accept-Language": "fr"}).text
    assert "État des agents" in page_fr and "Aucun agent publié." in page_fr


def test_runtime_messages_follow_the_server_language():
    from garnison_runtime import i18n as rt
    from garnison_runtime.worker import build_user_message

    job = {"run": {"id": 7, "trigger": "manual", "input": None}, "timezone": "Europe/Paris"}
    rt.set_lang("en")
    assert build_user_message(job).startswith("Do your task now.\n\n---\nRun #7, trigger manual.")
    assert rt.tx("Action `x` indisponible : pas de connexion à la passerelle MCP.") == (
        "Action `x` unavailable: no connection to the MCP gateway."
    )
    rt.set_lang(None)
    assert build_user_message(job).startswith("Exécute ta tâche maintenant.")


def test_cli_speaks_english(monkeypatch, tmp_path):
    import subprocess
    import sys

    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "apiVersion: garnison.dev/v1\nkind: Agent\nmetadata:\n  name: Veille\nspec:\n"
        "  model: { provider: ollama, name: x }\n  prompt: { text: hi }\n"
    )
    env = {"GARNISON_LANG": "en", "HOME": str(tmp_path)}
    code = "import sys; from garnison_cli.main import app; sys.argv[0] = 'gsn'; app()"
    out = subprocess.run([sys.executable, "-c", code, "validate", "-f", str(bad)],
                         capture_output=True, text=True, env=env)  # fmt: skip
    text = out.stdout + out.stderr
    assert "Invalid name: `Veille`." in text and "0 valid resource(s), 1 error(s)" in text
