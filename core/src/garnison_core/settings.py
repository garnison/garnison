"""Configuration du plan de contrôle, lue dans l'environnement."""

from __future__ import annotations

import os
from dataclasses import dataclass

MIN_TOKEN_LENGTH = 24


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str
    admin_token: str
    host: str = "0.0.0.0"
    port: int = 8740

    @classmethod
    def from_env(cls, *, require_token: bool = True) -> Settings:
        url = os.environ.get("GARNISON_DATABASE_URL", "").strip()
        token = os.environ.get("GARNISON_ADMIN_TOKEN", "").strip()
        if not url:
            raise ConfigError(
                "GARNISON_DATABASE_URL manquant "
                "(ex. postgresql+psycopg://garnison:motdepasse@localhost:5432/garnison)."
            )
        if require_token and len(token) < MIN_TOKEN_LENGTH:
            raise ConfigError(
                f"GARNISON_ADMIN_TOKEN manquant ou trop court ({MIN_TOKEN_LENGTH} caractères "
                "minimum). Génère-le avec : openssl rand -hex 32"
            )
        return cls(
            database_url=url,
            admin_token=token,
            host=os.environ.get("GARNISON_HOST", "0.0.0.0"),
            port=int(os.environ.get("GARNISON_PORT", "8740")),
        )
