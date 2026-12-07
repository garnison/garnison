"""Agents exposés en API : clients, clés, limites, webhooks de résultat.

- Clé client `gsk.<client>.<secret>` : seule son empreinte SHA-256 est gardée.
- Limites comptées en base (runs `client`) : débit par minute, quota par jour local.
- Webhooks : livrés par le réconciliateur (nouvelles tentatives qui survivent aux
  redémarrages), signés HMAC-SHA256 avec le secret du client. Un client ne peut viser que ses
  préfixes d'URL autorisés : sans cela, une clé API ferait appeler n'importe quelle machine
  du réseau par Garnison.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import ApiClientRow, RunRow

KEY_PREFIX = "gsk."
NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
FINAL = ("succeeded", "failed", "cancelled")
WEBHOOK_BACKOFF_S = [5, 30, 120, 600, 1800]  # 6 tentatives en tout, sur ~45 min
WEBHOOK_TIMEOUT_S = 8.0


class InvokeError(Exception):
    def __init__(self, status: int, error: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status, self.error, self.headers = status, error, headers


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


# --- Clients ------------------------------------------------------------------------------


def parse_rate(raw: str, unit: str) -> int:
    """`10/m` ou `200/d` → nombre ; un entier seul est accepté."""
    m = re.fullmatch(rf"\s*(\d+)\s*(?:/\s*{unit})?\s*", str(raw))
    if not m or int(m.group(1)) < 1:
        raise InvokeError(400, "bad_limit", f"Limite invalide : `{raw}` (ex. 10/{unit}).")
    return int(m.group(1))


def create_client(
    session: Session,
    name: str,
    agents: list[str],
    webhook_allow: list[str],
    rate_per_minute: int = 10,
    quota_per_day: int = 200,
    rotate: bool = False,
) -> tuple[ApiClientRow, str]:
    if not NAME_RE.match(name):
        raise InvokeError(400, "bad_name", f"Nom de client invalide : `{name}` (a-z, 0-9, -).")
    for prefix in webhook_allow:
        if not re.match(r"^https?://[^/\s]+/", prefix):
            raise InvokeError(
                400,
                "bad_webhook_allow",
                f"Préfixe de webhook invalide : `{prefix}` (schéma, hôte et `/` final requis, "
                "ex. http://n8n.local:5678/).",
            )
    row = session.get(ApiClientRow, name)
    if row is not None and row.revoked_at is None and not rotate:
        raise InvokeError(
            409, "exists", f"Le client `{name}` existe déjà (gsn apikey rotate {name})."
        )
    secret = secrets.token_urlsafe(32)
    if row is None:
        row = ApiClientRow(name=name)
        session.add(row)
    row.key_hash = _hash(secret)
    row.webhook_secret = secrets.token_hex(32)
    if not rotate or agents:
        row.agents = agents or ["*"]
    if not rotate or webhook_allow:
        row.webhook_allow = webhook_allow
    row.rate_per_minute, row.quota_per_day = rate_per_minute, quota_per_day
    row.revoked_at = None
    session.flush()
    return row, f"{KEY_PREFIX}{name}.{secret}"


def verify_key(session: Session, token: str) -> ApiClientRow | None:
    if not token.startswith(KEY_PREFIX):
        return None
    name, _, secret = token[len(KEY_PREFIX) :].partition(".")
    row = session.get(ApiClientRow, name)
    if row is None or row.revoked_at is not None or not secret:
        return None
    if not hmac.compare_digest(row.key_hash, _hash(secret)):
        return None
    return row


def client_dict(row: ApiClientRow, session: Session | None = None) -> dict[str, Any]:
    out = {
        "name": row.name,
        "agents": row.agents,
        "webhookAllow": row.webhook_allow,
        "ratePerMinute": row.rate_per_minute,
        "quotaPerDay": row.quota_per_day,
        "createdAt": row.created_at.isoformat() if row.created_at else None,
        "revoked": row.revoked_at is not None,
    }
    if session is not None:
        out["usedToday"] = used_today(session, row.name)
    return out


# --- Limites ------------------------------------------------------------------------------


def _day_start() -> datetime:
    from .budget import local_day
    from .runs import timezone

    day = local_day()
    return datetime(day.year, day.month, day.day, tzinfo=timezone()).astimezone(UTC)


def used_today(session: Session, client: str) -> int:
    return session.scalar(
        select(func.count(RunRow.id)).where(
            RunRow.client == client, RunRow.queued_at >= _day_start()
        )
    )


def check_limits(session: Session, client: ApiClientRow, agent: str) -> None:
    if "*" not in client.agents and agent not in client.agents:
        raise InvokeError(
            403, "forbidden_agent", f"Le client `{client.name}` n'a pas accès à l'agent `{agent}`."
        )
    last_minute = session.scalar(
        select(func.count(RunRow.id)).where(
            RunRow.client == client.name, RunRow.queued_at >= _now() - timedelta(minutes=1)
        )
    )
    if last_minute >= client.rate_per_minute:
        raise InvokeError(
            429,
            "rate_limited",
            f"Débit dépassé : {client.rate_per_minute} invocation(s) par minute.",
            headers={"Retry-After": "60"},
        )
    if used_today(session, client.name) >= client.quota_per_day:
        raise InvokeError(
            429,
            "quota_exceeded",
            f"Quota du jour atteint : {client.quota_per_day} invocation(s).",
            headers={"Retry-After": "3600"},
        )


def check_webhook(client: ApiClientRow | None, url: str | None) -> None:
    if url is None:
        return
    if not re.match(r"^https?://", url) or len(url) > 2000:
        raise InvokeError(400, "bad_webhook", "`webhook` doit être une URL http(s).")
    if client is None:  # l'administrateur
        return
    if not any(url.startswith(p) for p in client.webhook_allow):
        allowed = ", ".join(client.webhook_allow) or "aucun"
        raise InvokeError(
            403,
            "webhook_not_allowed",
            f"Webhook non autorisé pour `{client.name}` (préfixes autorisés : {allowed}).",
        )


# --- Webhooks -----------------------------------------------------------------------------


def result_payload(run: RunRow) -> dict[str, Any]:
    from .runs_api import run_dict

    d = run_dict(run)
    return {
        "type": "run.finished",
        "run": {
            k: d[k]
            for k in (
                "id",
                "agent",
                "status",
                "output",
                "error",
                "usage",
                "costEur",
                "queuedAt",
                "startedAt",
                "finishedAt",
                "durationSeconds",
            )
        },  # fmt: skip
    }


def sign(secret: str, body: bytes, ts: int) -> str:
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def mark_finished(run: RunRow) -> None:
    """À appeler quand un run se termine : programme la livraison de son webhook."""
    if run.callback_url and run.status in FINAL and run.webhook_status is None:
        run.webhook_status, run.webhook_next_at = "pending", _now()


def deliver_due(session: Session, post: Any = None, limit: int = 10) -> list[str]:
    """Livre les webhooks dus (appelé par le réconciliateur). Renvoie un résumé par envoi."""
    import time

    if post is None:
        import httpx2

        def post(url, content, headers):
            return httpx2.post(url, content=content, headers=headers, timeout=WEBHOOK_TIMEOUT_S)

    from .audit import record

    out = []
    # Runs terminés que le worker n'a pas clos lui-même (reprises épuisées, annulations).
    for run in session.scalars(
        select(RunRow).where(
            RunRow.callback_url.is_not(None),
            RunRow.webhook_status.is_(None),
            RunRow.status.in_(FINAL),
        )
    ):
        mark_finished(run)
    due = session.scalars(
        select(RunRow)
        .where(RunRow.webhook_status == "pending", RunRow.webhook_next_at <= _now())
        .order_by(RunRow.webhook_next_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for run in due:
        client = session.get(ApiClientRow, run.client) if run.client else None
        body = json.dumps(result_payload(run), ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "garnison-webhook"}
        if client is not None:
            headers["X-Garnison-Signature"] = sign(client.webhook_secret, body, int(time.time()))
        run.webhook_attempts += 1
        error = None
        try:
            r = post(run.callback_url, body, headers)
            if r.status_code >= 300:
                error = f"HTTP {r.status_code}"
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"[:300]
        if error is None:
            run.webhook_status, run.webhook_error, run.webhook_next_at = "delivered", None, None
        elif run.webhook_attempts > len(WEBHOOK_BACKOFF_S):
            run.webhook_status, run.webhook_error, run.webhook_next_at = "failed", error, None
        else:
            run.webhook_error = error
            delay = WEBHOOK_BACKOFF_S[run.webhook_attempts - 1]
            run.webhook_next_at = _now() + timedelta(seconds=delay)
        if run.webhook_status in ("delivered", "failed"):
            record(
                session, f"webhook.{run.webhook_status}", actor="system:reconciler",
                agent=run.agent, run_id=run.id, target=run.callback_url[:200],
                result="ok" if run.webhook_status == "delivered" else "failed",
                details={"attempts": run.webhook_attempts, "error": error, "client": run.client},
            )  # fmt: skip
        out.append(f"run #{run.id} : webhook {run.webhook_status} ({error or 'ok'})")
    return out
