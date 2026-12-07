import os

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL")
# Les messages sont écrits et testés en français ; l'anglais a ses propres tests (test_i18n*).
os.environ["GARNISON_LANGUAGE"] = "fr"
os.environ["GARNISON_LANG"] = "fr"
TOKEN = "t" * 32


@pytest.fixture(scope="session")
def engine():
    if not TEST_DB:
        pytest.skip("TEST_DATABASE_URL non défini : tests base de données ignorés")
    from garnison_core.db import make_engine
    from garnison_core.migrate import upgrade
    from sqlalchemy import text

    eng = make_engine(TEST_DB)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    upgrade(TEST_DB)
    yield eng
    eng.dispose()


@pytest.fixture
def settings():
    from garnison_core.settings import Settings

    return Settings(database_url=TEST_DB or "", admin_token=TOKEN)


@pytest.fixture
def make_client(engine, settings):
    from fastapi.testclient import TestClient
    from garnison_core.api import create_app
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text(
                "SET LOCAL session_replication_role = replica; "
                "TRUNCATE resources, runs, run_events, agent_tokens, model_usage, tool_calls, "
                "secret_values, audit_events, api_clients, agent_revisions, chat_sessions, "
                "share_links, benches "
                "RESTART IDENTITY CASCADE"
            )
        )

    def factory(token: str | None = TOKEN):
        client = TestClient(create_app(settings, engine))
        if token:
            client.headers["Authorization"] = f"Bearer {token}"
        return client

    return factory


@pytest.fixture
def client(make_client):
    return make_client()
