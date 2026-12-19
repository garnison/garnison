"""Approbations humaines : les actions de `approval.required_for` attendent une décision.

Sécurité : l'agent ne peut jamais appeler lui-même une action soumise à approbation
(agentgateway la refuse à son jeton). Il dépose une demande avec les arguments exacts ;
quand un humain approuve, c'est l'API qui exécute l'appel, via agentgateway, avec un jeton
d'une minute portant `approval` = <outil>.<action>. Ce qui part est donc exactement ce qui a
été validé, et une seule fois (une demande par appel d'outil, retrouvée après une reprise).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import json
import logging
import os
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import mcpgw, notify
from .audit import record
from .db import ApprovalRow, RunRow
from .runs import agent_row

log = logging.getLogger("garnison.approvals")
DEFAULT_TIMEOUT = timedelta(hours=1)
DECIDED = ("denied", "expired", "executed", "failed")


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def as_dict(a: ApprovalRow) -> dict[str, Any]:
    return {
        "id": a.id,
        "runId": a.run_id,
        "agent": a.agent,
        "tool": a.tool,
        "action": a.action,
        "arguments": a.arguments,
        "status": a.status,
        "requestedAt": _iso(a.requested_at),
        "expiresAt": _iso(a.expires_at),
        "decidedAt": _iso(a.decided_at),
        "decidedBy": a.decided_by,
        "comment": a.comment,
        "result": a.result,
        "isError": a.is_error,
    }


def notify_view(a: ApprovalRow, secrets: list[str] | None) -> dict[str, Any]:
    """Ce qui part vers les canaux de notification : secrets masqués.

    Sans liste de secrets (appelant qui n'y a pas accès), on ne prend pas de risque :
    arguments, résultat et commentaire sont retirés.
    """
    out = as_dict(a)
    if secrets is None:
        return {k: v for k, v in out.items() if k not in ("arguments", "result", "comment")}
    return redact(out, secrets)


def expire_due(
    session: Session,
    rows: list[ApprovalRow] | None = None,
    secrets: Callable[[Session], list[str]] | None = None,
) -> int:
    """Refus par défaut : une demande sans réponse à l'échéance est expirée.

    `secrets` donne les valeurs à masquer dans la notification (lue seulement si besoin).
    """
    now = _now()
    values: list[str] | None = None
    if rows is None:
        rows = list(
            session.scalars(
                select(ApprovalRow).where(
                    ApprovalRow.status == "pending", ApprovalRow.expires_at <= now
                )
            )
        )
    n = 0
    for a in rows:
        if a.status == "pending" and a.expires_at <= now:
            a.status, a.decided_at, a.decided_by = "expired", now, "system:expiry"
            a.result, a.is_error = "Demande expirée sans réponse : action refusée par défaut.", True
            record(
                session, "approval.expired", actor="system:expiry", agent=a.agent,
                target=f"{a.tool}.{a.action}", result="denied", run_id=a.run_id,
                details={"approval": a.id},
            )  # fmt: skip
            if secrets is not None and values is None:
                values = secrets(session)
            NOTIFIER.decided(notify_view(a, values))
            n += 1
    return n


NOTIFIER = notify.Notifier()
_TELEGRAM: dict[str, Any] = {}


def redact(value: Any, values: list[str]) -> Any:
    from .replay import redact as _redact

    return _redact(value, values)


def start_telegram(decide: Callable[[int, str, str], dict[str, Any]]) -> None:
    """Boutons Telegram : un seul fil de long polling par processus (le dernier `decide`)."""
    _TELEGRAM["decide"] = decide
    if not (NOTIFIER.telegram and NOTIFIER.tg_buttons):
        return
    if os.environ.get("GARNISON_NOTIFY_TELEGRAM_POLL", "true").lower() in ("0", "false", "no"):
        return
    if _TELEGRAM.get("thread") is not None:
        return
    stop = threading.Event()
    t = threading.Thread(
        target=NOTIFIER.poll_forever,
        args=(lambda i, v, who: _TELEGRAM["decide"](i, v, who), stop),
        name="telegram-poll",
        daemon=True,
    )
    _TELEGRAM.update(thread=t, stop=stop)
    t.start()
    log.info("Telegram approval buttons enabled (long polling)")


async def _call_via_gateway(
    url: str, token: str, public: str, args: dict[str, Any], run_id: int
) -> tuple[str, bool]:
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    headers = {"Authorization": f"Bearer {token}", "X-Garnison-Run": str(run_id)}
    http = httpx2.AsyncClient(headers=headers, timeout=90)
    async with Client(streamable_http_client(url, http_client=http)) as client:
        result = await client.call_tool(public, args, read_timeout_seconds=60)
    parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    if not parts and result.structured_content is not None:
        parts = [json.dumps(result.structured_content, ensure_ascii=False)]
    return "\n".join(parts) or "(résultat vide)", bool(result.is_error)


async def _list_full(url: str, token: str) -> list[dict[str, Any]]:
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=20)
    async with Client(streamable_http_client(url, http_client=http)) as client:
        tools = (await client.list_tools()).tools
    return [
        {"name": t.name, "description": t.description or "", "schema": t.input_schema or {}}
        for t in tools
    ]


def register(
    app: FastAPI,
    admin: Any,
    agent_dep: Any,
    db: Callable[[], Iterator[Session]],
    signer: mcpgw.Signer | None,
):
    global NOTIFIER
    if not NOTIFIER.injected:  # configuration relue au démarrage (un test peut injecter le sien)
        NOTIFIER = notify.Notifier()
    DB = Annotated[Session, Depends(db)]
    AgentName = Annotated[str, agent_dep]
    mcp_url = os.environ.get(
        "GARNISON_MCP_URL", os.environ.get("GARNISON_AGENT_MCP_URL", "http://garnison-mcp:3000/mcp")
    )

    def secret_values(session: Session) -> list[str]:
        """Valeurs des secrets, masquées dans ce qui part vers un canal de notification."""
        store = getattr(app.state, "secrets", None)
        return store.plaintexts(session) if store is not None else []

    def need_signer() -> mcpgw.Signer:
        if signer is None:
            raise HTTPException(
                503, detail={"error": "mcp_disabled", "message": "Passerelle MCP non configurée."}
            )
        return signer

    def gated_grants(session: Session, agent: str) -> list[tuple[str, str]]:
        """(outil, action) soumis à approbation et accordés à l'agent."""
        from .policies import tool_access

        row = agent_row(session, agent)
        if row is None:
            return []
        gated = set(mcpgw.gated_actions(row))
        out = []
        for access in tool_access(session, row):
            out += [(access.tool, a) for a in access.allowed if a in gated]
        return out

    @app.get("/v1/agent/approval-tools")
    async def approval_tools(agent: AgentName, session: DB) -> dict[str, Any]:
        """Définitions des actions soumises à approbation : agentgateway les masque à l'agent
        (il ne peut pas les appeler), le runtime doit pourtant les proposer au modèle."""
        grants = gated_grants(session, agent)
        if not grants:
            return {"items": []}
        s = need_signer()
        lister = getattr(app.state, "mcp_list_full", None) or _list_full
        try:
            listed = await lister(mcp_url, s.token(mcpgw.CATALOG_SUBJECT, ttl=60))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(
                502,
                detail={"error": "mcp_unreachable", "message": f"Passerelle MCP : {exc}"},
            ) from exc
        by_name = {t["name"]: t for t in listed}
        items = []
        for tool, action in grants:
            t = by_name.get(f"{tool}_{action}")
            if t is not None:
                items.append(
                    {
                        "public": t["name"],
                        "ref": tool,
                        "action": action,
                        "description": t["description"],
                        "schema": t["schema"],
                    }
                )
        return {"items": items}

    @app.post("/v1/agent/runs/{run_id}/approvals")
    def request_approval(
        run_id: int, agent: AgentName, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        run = session.get(RunRow, run_id)
        if run is None or run.agent != agent:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Run #{run_id} introuvable."}
            )
        call_id, tool, action = body.get("callId"), body.get("tool"), body.get("action")
        args = body.get("arguments") or {}
        if not (isinstance(call_id, str) and isinstance(tool, str) and isinstance(action, str)):
            raise HTTPException(
                400,
                detail={"error": "bad_request", "message": "`callId`, `tool` et `action` requis."},
            )
        existing = session.scalars(
            select(ApprovalRow).where(ApprovalRow.run_id == run_id, ApprovalRow.call_id == call_id)
        ).one_or_none()
        if existing is not None:  # reprise après coupure : même demande, même décision
            expire_due(session, [existing], secret_values)
            session.commit()
            return as_dict(existing)
        if (tool, action) not in gated_grants(session, agent):
            raise HTTPException(
                403,
                detail={
                    "error": "not_gated",
                    "message": f"`{tool}.{action}` n'est pas une action soumise à approbation "
                    "accordée à cet agent.",
                },
            )
        from .units import parse_duration

        spec = agent_row(session, agent).manifest["spec"]
        raw = (spec.get("approval") or {}).get("timeout")
        timeout = parse_duration(raw) if raw else DEFAULT_TIMEOUT
        a = ApprovalRow(
            run_id=run_id,
            call_id=call_id[:128],
            agent=agent,
            tool=tool,
            action=action,
            arguments=args,
            status="pending",
            requested_at=_now(),
            expires_at=_now() + timeout,
        )
        session.add(a)
        session.flush()
        record(
            session, "approval.requested", actor=f"agent:{agent}", agent=agent,
            target=f"{tool}.{action}", run_id=run_id,
            details={"approval": a.id, "arguments": args, "expiresAt": a.expires_at.isoformat()},
        )  # fmt: skip
        session.commit()
        out = as_dict(a)
        NOTIFIER.requested(notify_view(a, secret_values(session)))
        return out

    @app.get("/v1/agent/approvals/{approval_id}")
    def poll(approval_id: int, agent: AgentName, session: DB) -> dict[str, Any]:
        a = session.get(ApprovalRow, approval_id)
        if a is None or a.agent != agent:
            raise HTTPException(
                404, detail={"error": "not_found", "message": "Demande introuvable."}
            )
        if expire_due(session, [a], secret_values):
            session.commit()
        return as_dict(a)

    @app.get("/v1/approvals", dependencies=[admin])
    def list_approvals(
        session: DB,
        status: Annotated[str | None, Query()] = "pending",
        agent: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        if expire_due(session, secrets=secret_values):
            session.commit()
        stmt = select(ApprovalRow).order_by(ApprovalRow.id.desc()).limit(limit)
        if status and status != "all":
            stmt = stmt.where(ApprovalRow.status == status)
        if agent:
            stmt = stmt.where(ApprovalRow.agent == agent)
        return {"items": [as_dict(a) for a in session.scalars(stmt)]}

    def _pending(session: Session, approval_id: int) -> ApprovalRow:
        a = session.get(ApprovalRow, approval_id)
        if a is None:
            raise HTTPException(
                404,
                detail={"error": "not_found", "message": f"Demande #{approval_id} introuvable."},
            )
        expire_due(session, [a], secret_values)
        if a.status != "pending":
            session.commit()
            raise _already_decided(a)
        return a

    def _already_decided(a: ApprovalRow) -> HTTPException:
        return HTTPException(
            409,
            detail={
                "error": "already_decided",
                "message": f"Demande #{a.id} déjà traitée ({a.status}).",
            },
        )

    def _claim(session: Session, a: ApprovalRow, status: str, actor: str, note: str | None):
        """Prend la décision de façon atomique : UPDATE … WHERE status = 'pending'.

        Deux décideurs simultanés (Telegram dans son fil, tableau de bord, CLI) lisent tous deux
        « pending » ; seul le premier UPDATE touche la ligne, le second (bloqué sur le verrou de
        ligne puis réévalué) n'en touche aucune et reçoit un 409 : l'action n'est jamais exécutée
        deux fois.
        """
        now = _now()
        res = session.execute(
            update(ApprovalRow)
            .where(ApprovalRow.id == a.id, ApprovalRow.status == "pending")
            .values(status=status, decided_at=now, decided_by=actor, comment=note)
            .execution_options(synchronize_session=False)
        )
        if res.rowcount != 1:
            session.rollback()
            session.refresh(a)
            raise _already_decided(a)
        a.status, a.decided_at, a.decided_by, a.comment = status, now, actor, note

    async def decide(
        session: Session, approval_id: int, verdict: str, actor: str, note: str | None = None
    ) -> ApprovalRow:
        """Applique une décision humaine (tableau de bord, CLI, MCP ou Telegram)."""
        a = _pending(session, approval_id)
        if verdict == "deny":
            _claim(session, a, "denied", actor, note)
            a.result = "Action refusée par un humain" + (f" : {note}" if note else ".")
            a.is_error = True
            record(
                session, "approval.denied", actor=actor, agent=a.agent,
                target=f"{a.tool}.{a.action}", result="denied", run_id=a.run_id,
                details={"approval": a.id, "reason": note},
            )  # fmt: skip
            session.commit()
            NOTIFIER.decided(notify_view(a, secret_values(session)))
            return a
        s = need_signer()
        _claim(session, a, "approved", actor, note)
        record(
            session, "approval.approved", actor=actor, agent=a.agent,
            target=f"{a.tool}.{a.action}", run_id=a.run_id,
            details={"approval": a.id, "comment": a.comment},
        )  # fmt: skip
        session.commit()  # la décision est acquise même si l'exécution échoue
        token = s.token(a.agent, ttl=60, extra={"approval": f"{a.tool}.{a.action}"})
        caller = getattr(app.state, "mcp_call_tool", None) or _call_via_gateway
        try:
            text, is_error = await caller(
                mcp_url, token, f"{a.tool}_{a.action}", a.arguments, a.run_id
            )
        except Exception as exc:  # noqa: BLE001
            text, is_error = f"Exécution impossible via la passerelle MCP : {exc}", True
        a.status = "failed" if is_error else "executed"
        a.result, a.is_error = text[:20_000], is_error
        session.commit()
        NOTIFIER.decided(notify_view(a, secret_values(session)))
        return a

    @app.post("/v1/approvals/{approval_id}/approve", dependencies=[admin])
    async def approve(
        approval_id: int, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        a = await decide(session, approval_id, "approve", "admin", (body or {}).get("comment"))
        return as_dict(a)

    @app.post("/v1/approvals/{approval_id}/deny", dependencies=[admin])
    async def deny(
        approval_id: int, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        a = await decide(session, approval_id, "deny", "admin", (body or {}).get("reason"))
        return as_dict(a)

    def decide_sync(approval_id: int, verdict: str, actor: str) -> dict[str, Any]:
        """Pour le fil Telegram (hors boucle asyncio) : session dédiée, erreurs lisibles."""
        import asyncio

        gen = db()
        session = next(gen)
        try:
            a = asyncio.run(decide(session, approval_id, verdict, actor))
            return as_dict(a)
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            from .i18n import translate

            message = detail.get("message") or str(exc.detail)
            raise notify.DecisionError(translate(message)) from exc
        finally:
            gen.close()

    app.state.approval_decide = decide_sync
    start_telegram(decide_sync)
