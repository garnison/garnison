"""Magasin de secrets : valeurs chiffrées au repos (AES-256-GCM), jamais réaffichées.

- La clé maître (32 octets) est un fichier généré au premier démarrage (volume `keys`).
  La perdre, c'est perdre les secrets : elle fait partie des sauvegardes.
- Chaque valeur est chiffrée avec un nonce aléatoire ; le nom du secret sert de données
  associées (AAD), si bien qu'une valeur recopiée sous un autre nom ne se déchiffre pas.
- Consommateurs : la passerelle modèles (déchiffre au moment de l'appel) et la passerelle
  MCP, qui lit chaque secret dans un fichier écrit par l'API (volume `mcpsecrets`).
"""

from __future__ import annotations

import base64
import os
import re
import secrets as _secrets
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SecretValueRow

KEY_BYTES = 32
MAX_VALUE_BYTES = 16_384


class SecretError(Exception):
    pass


class MasterKey:
    def __init__(self, key: bytes, key_id: str):
        if len(key) != KEY_BYTES:
            raise SecretError("clé maître invalide : 32 octets attendus")
        self.key, self.key_id = key, key_id

    @classmethod
    def load_or_create(cls, path: Path, create: bool = True) -> MasterKey:
        import hashlib

        if not path.exists() and not create:
            raise SecretError(f"clé maître introuvable : {path}")
        if path.exists():
            key = base64.b64decode(path.read_text(encoding="ascii").strip())
        else:
            key = _secrets.token_bytes(KEY_BYTES)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as fh:
                fh.write(base64.b64encode(key).decode() + "\n")
        return cls(key, hashlib.sha256(key).hexdigest()[:12])

    @classmethod
    def from_env(cls, create: bool = True) -> MasterKey | None:
        """Seule l'API crée la clé ; les passerelles ne font que la lire."""
        path = os.environ.get("GARNISON_MASTER_KEY_FILE")
        return cls.load_or_create(Path(path), create=create) if path else None

    def encrypt(self, name: str, value: str) -> tuple[bytes, bytes]:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        nonce = _secrets.token_bytes(12)
        return nonce, AESGCM(self.key).encrypt(nonce, value.encode(), name.encode())

    def decrypt(self, name: str, nonce: bytes, ciphertext: bytes) -> str:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        try:
            return AESGCM(self.key).decrypt(nonce, ciphertext, name.encode()).decode()
        except InvalidTag as exc:
            raise SecretError(f"Secret `{name}` indéchiffrable (clé maître différente ?).") from exc


# --- Valeurs ------------------------------------------------------------------------------


def set_value(session: Session, key: MasterKey, name: str, value: str) -> SecretValueRow:
    if not value:
        raise SecretError("Valeur vide.")
    if len(value.encode()) > MAX_VALUE_BYTES:
        raise SecretError(f"Valeur trop longue ({MAX_VALUE_BYTES} octets au plus).")
    nonce, ciphertext = key.encrypt(name, value)
    row = session.get(SecretValueRow, name)
    now = datetime.now(UTC)
    if row is None:
        row = SecretValueRow(name=name, version=1, created_at=now)
        session.add(row)
    else:
        row.version += 1
        row.rotated_at = now
    row.nonce, row.ciphertext, row.key_id = nonce, ciphertext, key.key_id
    session.flush()
    return row


def get_value(session: Session, key: MasterKey, name: str) -> str | None:
    row = session.get(SecretValueRow, name)
    if row is None:
        return None
    return key.decrypt(name, row.nonce, row.ciphertext)


def value_info(session: Session) -> dict[str, SecretValueRow]:
    return {r.name: r for r in session.scalars(select(SecretValueRow))}


def delete_value(session: Session, name: str) -> None:
    row = session.get(SecretValueRow, name)
    if row is not None:
        session.delete(row)


# --- Fichiers pour la passerelle MCP -------------------------------------------------------


def tool_secret_refs(session: Session) -> set[str]:
    from .db import ResourceRow

    tools = session.scalars(select(ResourceRow).where(ResourceRow.kind == "Tool"))
    return {t.manifest["spec"]["secretRef"] for t in tools if t.manifest["spec"].get("secretRef")}


def materialize(
    session: Session, key: MasterKey, directory: Path, only: set[str] | None = None
) -> list[str]:
    """Écrit un fichier par secret utile à la passerelle MCP et retire les autres.

    `only` : noms à publier (par défaut, les secrets référencés par un Tool). Une clé de
    modèle n'a rien à faire chez la passerelle MCP.
    """
    directory.mkdir(parents=True, exist_ok=True)
    wanted = tool_secret_refs(session) if only is None else only
    written = []
    names = set()
    for row in session.scalars(select(SecretValueRow)):
        if row.name not in wanted:
            continue
        value = key.decrypt(row.name, row.nonce, row.ciphertext)
        path = directory / row.name
        names.add(row.name)
        if not path.exists() or path.read_text(encoding="utf-8") != value:
            tmp = directory / f".{row.name}.tmp"
            tmp.write_text(value, encoding="utf-8")
            os.chmod(tmp, 0o640)
            os.replace(tmp, path)
            written.append(row.name)
    for path in directory.iterdir():
        if path.is_file() and not path.name.startswith(".") and path.name not in names:
            path.unlink()
    return written


# --- Masquage -------------------------------------------------------------------------------

MASK = "••••"
# Formes reconnaissables de clés, masquées même si la valeur n'est pas dans le magasin.
KNOWN_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"gsa\.[a-z0-9-]+\.[A-Za-z0-9_\-]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{16,}"),
]


def mask(text: str | None, values: list[str]) -> str | None:
    """Remplace toute valeur de secret, et toute forme de clé connue, par ••••."""
    if not text:
        return text
    for v in sorted({v for v in values if len(v) >= 6}, key=len, reverse=True):
        text = text.replace(v, MASK)
    for pattern in KNOWN_PATTERNS:
        text = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + MASK, text)
    return text
