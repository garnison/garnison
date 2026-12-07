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
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import mcpgw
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


def expire_due(session: Session, rows: list[ApprovalRow] | None = None) -> int:
    """Refus par défaut : une demande sans réponse à l'échéance est expirée."""
    now = _now()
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
            n += 1
    return n


def notify(approval: dict[str, Any]) -> None:
    """Notification optionnelle (GARNISON_APPROVAL_WEBHOOK_URL) : un POST JSON, par exemple
    vers n8n qui relaie sur Telegram ou Slack. Ne bloque jamais la demande."""
    url = os.environ.get("GARNISON_APPROVAL_WEBHOOK_URL")
    if not url:
        return

    def send() -> None:
        import httpx2

        body = {
            "type": "approval.requested",
            "approval": approval,
            "approve": f"gsn approve {approval['id']}",
            "deny": f"gsn deny {approval['id']}",
        }
        try:
            httpx2.post(url, json=body, timeout=10).raise_for_status()
        except Exception as exc:  # noqa: BLE001
            log.warning("approval notification not sent: %s", exc)

    threading.Thread(target=send, daemon=True).start()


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
    DB = Annotated[Session, Depends(db)]
    AgentName = Annotated[str, agent_dep]
    mcp_url = os.environ.get(
        "GARNISON_MCP_URL", os.environ.get("GARNISON_AGENT_MCP_URL", "http://garnison-mcp:3000/mcp")
    )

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
            expire_due(session, [existing])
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
        notify(out)
        return out

    @app.get("/v1/agent/approvals/{approval_id}")
    def poll(approval_id: int, agent: AgentName, session: DB) -> dict[str, Any]:
        a = session.get(ApprovalRow, approval_id)
        if a is None or a.agent != agent:
            raise HTTPException(
                404, detail={"error": "not_found", "message": "Demande introuvable."}
            )
        if expire_due(session, [a]):
            session.commit()
        return as_dict(a)

    @app.get("/v1/approvals", dependencies=[admin])
    def list_approvals(
        session: DB,
        status: Annotated[str | None, Query()] = "pending",
        agent: Annotated[str | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        if expire_due(session):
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
        expire_due(session, [a])
        if a.status != "pending":
            session.commit()
            raise HTTPException(
                409,
                detail={
                    "error": "already_decided",
                    "message": f"Demande #{a.id} déjà traitée ({a.status}).",
                },
            )
        return a

    @app.post("/v1/approvals/{approval_id}/approve", dependencies=[admin])
    async def approve(
        approval_id: int, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        a = _pending(session, approval_id)
        s = need_signer()
        a.status, a.decided_at, a.decided_by = "approved", _now(), "admin"
        a.comment = (body or {}).get("comment")
        record(
            session, "approval.approved", actor="admin", agent=a.agent,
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
        return as_dict(a)

    @app.post("/v1/approvals/{approval_id}/deny", dependencies=[admin])
    def deny(
        approval_id: int, session: DB, body: Annotated[dict[str, Any] | None, Body()] = None
    ) -> dict[str, Any]:
        a = _pending(session, approval_id)
        reason = (body or {}).get("reason")
        a.status, a.decided_at, a.decided_by, a.comment = "denied", _now(), "admin", reason
        a.result = "Action refusée par un humain" + (f" : {reason}" if reason else ".")
        a.is_error = True
        record(
            session, "approval.denied", actor="admin", agent=a.agent,
            target=f"{a.tool}.{a.action}", result="denied", run_id=a.run_id,
            details={"approval": a.id, "reason": reason},
        )  # fmt: skip
        session.commit()
        return as_dict(a)
