"""Routes du journal d'audit : lecture filtrée, export CSV/JSON, vérification de la chaîne.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import csv
import io
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .db import AuditEventRow

CSV_COLUMNS = [
    "id", "ts", "actor", "agent", "kind", "target", "action", "result",
    "costEur", "durationMs", "runId", "details", "hash",
]  # fmt: skip


def parse_since(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        from .units import parse_duration

        return datetime.now(UTC) - parse_duration(raw)
    except Exception:  # noqa: BLE001 - on tente ensuite une date ISO
        pass
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise HTTPException(
            400,
            detail={
                "error": "bad_since",
                "message": f"`since` invalide : `{raw}`.",
                "hint": "Une durée (24h, 7d) ou une date ISO (2026-11-22T07:00).",
            },
        ) from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    @app.get("/v1/audit/verify", dependencies=[admin])
    def verify(session: DB) -> dict[str, Any]:
        return audit.verify(session)

    @app.get("/v1/audit", dependencies=[admin], response_model=None)
    def list_audit(
        session: DB,
        agent: Annotated[str | None, Query()] = None,
        since: Annotated[str | None, Query()] = None,
        kind: Annotated[str | None, Query()] = None,
        run: Annotated[int | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=20000)] = 1000,
        format: Annotated[str, Query(pattern="^(json|csv)$")] = "json",
    ) -> Any:
        stmt = select(AuditEventRow).order_by(AuditEventRow.id)
        if agent:
            stmt = stmt.where(AuditEventRow.agent == agent)
        if kind:
            stmt = stmt.where(AuditEventRow.kind.startswith(kind))
        if run is not None:
            stmt = stmt.where(AuditEventRow.run_id == run)
        start = parse_since(since)
        if start is not None:
            stmt = stmt.where(AuditEventRow.ts >= start)
        rows = [audit.as_dict(r) for r in session.scalars(stmt.limit(limit))]
        if format == "csv":
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                details = (
                    "" if r["details"] is None else json.dumps(r["details"], ensure_ascii=False)
                )
                w.writerow({**r, "details": details})
            return Response(buf.getvalue(), media_type="text/csv; charset=utf-8")
        return {"items": rows}
