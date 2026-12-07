import pytest
from garnison_core.settings import ConfigError, Settings


def test_settings_require_url_and_long_token(monkeypatch):
    monkeypatch.delenv("GARNISON_DATABASE_URL", raising=False)
    monkeypatch.setenv("GARNISON_ADMIN_TOKEN", "x" * 32)
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        Settings.from_env()
    monkeypatch.setenv("GARNISON_DATABASE_URL", "postgresql+psycopg://u:p@h/d")
    monkeypatch.setenv("GARNISON_ADMIN_TOKEN", "court")
    with pytest.raises(ConfigError, match="trop court"):
        Settings.from_env()
    monkeypatch.setenv("GARNISON_ADMIN_TOKEN", "x" * 32)
    s = Settings.from_env()
    assert s.port == 8740
