"""Intégration d'agentgateway, la passerelle MCP de Garnison.

Garnison ne relaie pas lui-même les appels d'outils : il s'appuie sur agentgateway
(Linux Foundation, Apache-2.0). Garnison :
- signe un jeton JWT court par agent (claim `sub` = nom de l'agent) ;
- génère la configuration d'agentgateway à partir des ressources : une cible par Tool,
  une règle d'autorisation par agent et par outil accordé ;
- refuse tout par défaut : une liste de règles vide autoriserait TOUT dans agentgateway,
  donc la première règle est toujours `false`.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ResourceRow

ISSUER = "garnison"
AUDIENCE = "garnison-mcp"
MODELS_AUDIENCE = "garnison-models"  # passerelle modèles : refusé par la passerelle MCP
CATALOG_SUBJECT = "garnison-catalog"
TOKEN_TTL_S = 3600
GATEWAY_PORT = 3000
BRIDGE_PORT = 8000


def tool_container_name(tool: str) -> str:
    return f"garnison-tool-{tool}"


def tool_url(tool: ResourceRow) -> str:
    """URL de l'amont MCP vue depuis agentgateway."""
    spec = tool.manifest["spec"]
    if spec.get("url"):
        return spec["url"]
    if spec["transport"] == "stdio":
        return f"http://{tool_container_name(tool.name)}:{BRIDGE_PORT}/mcp"
    port, path = spec.get("port", 8000), spec.get("path", "/mcp")
    return f"http://{tool_container_name(tool.name)}:{port}{path}"


def selector_matches(selector: dict[str, str], labels: dict[str, str]) -> bool:
    return all(labels.get(k) == v for k, v in selector.items())


# --- Clé et jetons ---------------------------------------------------------------------


@dataclass
class Signer:
    key: Any
    kid: str

    @classmethod
    def load_or_create(cls, path: Path) -> Signer:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        if path.exists():
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            key = ec.generate_private_key(ec.SECP256R1())
            path.parent.mkdir(parents=True, exist_ok=True)
            pem = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(pem)
        pub = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        return cls(key=key, kid=hashlib.sha256(pub).hexdigest()[:16])

    def jwks(self) -> dict[str, Any]:
        from jwt.algorithms import ECAlgorithm

        jwk = json.loads(ECAlgorithm.to_jwk(self.key.public_key()))
        jwk.update({"kid": self.kid, "use": "sig", "alg": "ES256"})
        return {"keys": [jwk]}

    def write_jwks(self, path: Path) -> None:
        _atomic_write(path, json.dumps(self.jwks(), indent=2))

    def token(
        self,
        subject: str,
        ttl: int = TOKEN_TTL_S,
        audience: str = AUDIENCE,
        extra: dict[str, Any] | None = None,
    ) -> str:
        import jwt

        now = int(time.time())
        claims = {"iss": ISSUER, "aud": audience, "sub": subject, "iat": now, "exp": now + ttl}
        claims.update(extra or {})
        return jwt.encode(claims, self.key, algorithm="ES256", headers={"kid": self.kid})


class JwksVerifier:
    """Vérifie les JWT d'agents avec le JWKS publié par l'API (relu s'il change)."""

    def __init__(self, path: Path, audience: str):
        self.path, self.audience = path, audience
        self._mtime: float | None = None
        self._keys: dict[str, Any] = {}

    def _load(self) -> None:
        import jwt

        mtime = self.path.stat().st_mtime
        if mtime != self._mtime:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._keys = {k["kid"]: jwt.PyJWK(k).key for k in data.get("keys", [])}
            self._mtime = mtime

    def subject(self, token: str) -> str | None:
        import jwt

        try:
            self._load()
            kid = jwt.get_unverified_header(token).get("kid")
            key = self._keys.get(kid)
            if key is None:
                return None
            claims = jwt.decode(
                token, key, algorithms=["ES256"], audience=self.audience, issuer=ISSUER
            )
        except (OSError, ValueError, jwt.PyJWTError):
            return None
        sub = claims.get("sub")
        return sub if isinstance(sub, str) else None


# --- Configuration d'agentgateway -------------------------------------------------------


@dataclass
class GatewayConfig:
    config: dict[str, Any]
    skipped: list[str]  # outils non publiés, avec la raison

    def render(self) -> str:
        header = "# Généré par le réconciliateur Garnison : ne pas modifier à la main.\n"
        return header + yaml.safe_dump(self.config, sort_keys=False, allow_unicode=True)


def build_config(
    session: Session, jwks_path: str = "/cfg/jwks.json", secrets_dir: str = "/secrets"
) -> GatewayConfig:
    tools = {
        t.name: t
        for t in session.scalars(
            select(ResourceRow).where(ResourceRow.kind == "Tool").order_by(ResourceRow.name)
        )
    }
    secrets = {
        s.name: s for s in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Secret"))
    }
    agents = session.scalars(
        select(ResourceRow).where(ResourceRow.kind == "Agent").order_by(ResourceRow.name)
    )

    from .secrets_store import value_info

    stored = set(value_info(session))
    targets: list[dict[str, Any]] = []
    skipped: list[str] = []
    published: set[str] = set()
    for name, tool in tools.items():
        spec = tool.manifest["spec"]
        target: dict[str, Any] = {"name": name, "mcp": {"host": tool_url(tool)}}
        ref = spec.get("secretRef")
        if ref:
            secret = secrets.get(ref)
            source = secret.manifest["spec"]["source"] if secret else {}
            if source.get("store"):
                # Fichier écrit par l'API, relu à chaud par agentgateway (rotation sans coupure).
                # Pas de valeur : l'outil n'est pas publié, plutôt que de bloquer la passerelle.
                if ref not in stored:
                    skipped.append(f"{name} : Secret `{ref}` sans valeur (gsn secret create {ref})")
                    continue
                target["policies"] = {"backendAuth": {"key": {"file": f"{secrets_dir}/{ref}"}}}
            elif source.get("env"):
                target["policies"] = {"backendAuth": {"key": f"${source['env']}"}}
            else:
                skipped.append(f"{name} : Secret `{ref}` introuvable ou sans source utilisable")
                continue
        targets.append(target)
        published.add(name)

    # Refus par défaut : sans cette règle, une liste vide autoriserait tout.
    from .policies import tool_access

    rules = ["false"]
    for agent in agents:
        gated = set(gated_actions(agent))
        for access in tool_access(session, agent, tools):
            if access.tool not in published or not access.allowed:
                continue
            free = [a for a in access.allowed if a not in gated]
            if free:
                rules.append(
                    f"jwt.sub == {json.dumps(agent.name)}"
                    f" && mcp.tool.target == {json.dumps(access.tool)}"
                    f" && mcp.tool.name in {json.dumps(free)}"
                )
            # Action soumise à approbation : jamais avec le jeton de l'agent. Seul un jeton
            # d'une minute, émis par l'API au moment d'exécuter une demande approuvée, et
            # portant `approval` = <outil>.<action>, passe.
            for action in sorted(gated & set(access.allowed)):
                rules.append(
                    f"jwt.sub == {json.dumps(agent.name)}"
                    f" && mcp.tool.target == {json.dumps(access.tool)}"
                    f" && mcp.tool.name == {json.dumps(action)}"
                    f" && jwt.approval == {json.dumps(f'{access.tool}.{action}')}"
                )
    # Le plan de contrôle peut lister le catalogue, jamais appeler un outil.
    rules.append(f'jwt.sub == "{CATALOG_SUBJECT}" && mcp.methodName == "tools/list"')

    config = {
        # Journal JSON sur la sortie standard, relevé par le réconciliateur (table tool_calls).
        "config": {"logging": {"format": "json"}},
        "frontendPolicies": {
            "accessLog": {"add": {"garnison_run": 'request.headers["x-garnison-run"]'}}
        },
        "mcp": {
            "port": GATEWAY_PORT,
            "prefixMode": "always",
            "targets": targets,
            "policies": {
                "jwtAuth": {
                    "mode": "strict",
                    "issuer": ISSUER,
                    "audiences": [AUDIENCE],
                    "jwks": {"file": jwks_path},
                },
                "mcpAuthorization": {"rules": rules},
            },
        },
    }
    return GatewayConfig(config=config, skipped=skipped)


def gated_actions(agent: Any) -> list[str]:
    """Actions de l'agent soumises à approbation humaine (`approval.required_for`)."""
    spec = agent.manifest["spec"] if hasattr(agent, "manifest") else agent
    return list(((spec.get("approval") or {}).get("required_for")) or [])


def parse_log_line(line: str) -> dict[str, Any] | None:
    """Une ligne du journal JSON d'agentgateway → un appel d'outil, ou None."""
    try:
        e = json.loads(line)
    except ValueError:
        return None
    if not isinstance(e, dict) or e.get("mcp.method.name") != "tools/call":
        return None
    from datetime import datetime

    status = int(e.get("http.status") or 0)
    run = str(e.get("garnison_run") or "")
    duration = str(e.get("duration") or "")
    return {
        "ts": datetime.fromisoformat(str(e["time"]).replace("Z", "+00:00")),
        "agent": str(e.get("jwt.sub") or "?")[:63],
        "run_id": int(run) if run.isdigit() else None,
        "tool": str(e.get("mcp.target") or "?")[:63],
        "action": str(e.get("gen_ai.tool.name") or "?")[:128],
        "allowed": status < 400 and e.get("reason") != "Authorization",
        "http_status": status,
        "reason": e.get("reason"),
        "error": e.get("error"),
        "duration_ms": int(duration[:-2])
        if duration.endswith("ms") and duration[:-2].isdigit()
        else None,
    }


def write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    _atomic_write(path, content)
    return True


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def access_for(session: Session, tool: ResourceRow) -> list[dict[str, Any]]:
    """Pour un outil : quels agents le demandent, et ce qu'ils peuvent réellement en faire."""
    from .policies import tool_access

    out = []
    for agent in session.scalars(
        select(ResourceRow).where(ResourceRow.kind == "Agent").order_by(ResourceRow.name)
    ):
        for a in tool_access(session, agent, {tool.name: tool}):
            if a.tool != tool.name:
                continue
            out.append(
                {
                    "agent": agent.name,
                    "actions": a.allowed,
                    "denied": a.denied,
                    "allowed": bool(a.allowed),
                    "reason": a.problem,
                }
            )
    return out
