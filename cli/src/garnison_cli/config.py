"""Contextes de connexion (~/.garnison/config), sur le modèle de kubeconfig."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class ConfigError(RuntimeError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class Context:
    name: str
    url: str
    token: str


def config_path() -> Path:
    return Path(os.environ.get("GARNISON_CONFIG", "~/.garnison/config")).expanduser()


def load() -> dict[str, Any]:
    path = config_path()
    if not path.exists():
        return {"current-context": None, "contexts": {}}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Fichier de configuration illisible : {path} ({exc}).") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"Fichier de configuration invalide : {path}.")
    data.setdefault("current-context", None)
    data.setdefault("contexts", {})
    return data


def save(data: dict[str, Any]) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, sort_keys=False, allow_unicode=True)
    os.replace(tmp, path)
    return path


def is_too_open(path: Path) -> bool:
    return path.exists() and bool(path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO))


def resolve(name: str | None = None) -> Context:
    """Contexte actif. GARNISON_URL + GARNISON_TOKEN priment sur le fichier."""
    env_url, env_token = os.environ.get("GARNISON_URL"), os.environ.get("GARNISON_TOKEN")
    if name is None and env_url and env_token:
        return Context("<env>", env_url.rstrip("/"), env_token)
    data = load()
    name = name or data.get("current-context")
    if not name:
        raise ConfigError(
            "Aucun contexte configuré.",
            "gsn config set-context <nom> --url http://hote:8740 --token <jeton> --use",
        )
    ctx = data["contexts"].get(name)
    if not isinstance(ctx, dict) or not ctx.get("url") or not ctx.get("token"):
        known = ", ".join(data["contexts"]) or "aucun"
        raise ConfigError(f"Contexte `{name}` introuvable ou incomplet.", f"Contextes : {known}.")
    return Context(name, str(ctx["url"]).rstrip("/"), str(ctx["token"]))
