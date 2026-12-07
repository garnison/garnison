"""Routes du magasin de secrets. Aucune route ne renvoie jamais une valeur.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import logging
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session, sessionmaker

from . import secrets_store as S
from . import store
from .validation import validate_objects

log = logging.getLogger("garnison.secrets")


class SecretsContext:
    def __init__(self, sessions: sessionmaker):
        self.sessions = sessions
        self.master = S.MasterKey.from_env()
        d = os.environ.get("GARNISON_MCP_SECRETS_DIR")
        self.directory = Path(d) if d else None

    def materialize(self, session: Session) -> None:
        if self.master is not None and self.directory is not None:
            written = S.materialize(session, self.master, self.directory)
            if written:
                log.info("secrets published for the MCP gateway: %s", ", ".join(written))

    def plaintexts(self, session: Session) -> list[str]:
        if self.master is None:
            return []
        out = []
        for name, row in S.value_info(session).items():
            try:
                out.append(self.master.decrypt(name, row.nonce, row.ciphertext))
            except S.SecretError:
                continue
        return out


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]], ctx: SecretsContext):
    DB = Annotated[Session, Depends(db)]
    app.state.secrets = ctx

    def need_master() -> S.MasterKey:
        if ctx.master is None:
            raise HTTPException(
                503,
                detail={
                    "error": "secrets_disabled",
                    "message": "Magasin de secrets non configuré "
                    "(GARNISON_MASTER_KEY_FILE absent).",
                },
            )
        return ctx.master

    @app.post("/v1/secrets/{name}/value", dependencies=[admin])
    def put_value(
        name: str, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        master = need_master()
        value, mode = body.get("value"), body.get("mode", "set")
        if not isinstance(value, str) or not value:
            raise HTTPException(
                400,
                detail={"error": "bad_value", "message": "`value` doit être un texte non vide."},
            )
        if mode not in ("create", "rotate", "set"):
            raise HTTPException(
                400, detail={"error": "bad_mode", "message": "`mode` : create, rotate ou set."}
            )
        row = store.get_row(session, "Secret", name)
        if row is None:
            manifest = {
                "apiVersion": "garnison.dev/v1",
                "kind": "Secret",
                "metadata": {"name": name, "description": body.get("description")},
                "spec": {"source": {"store": True}},
            }
            report = validate_objects([manifest], remote=True)
            if not report.ok:
                raise HTTPException(
                    422, detail={"error": "invalid", "message": report.errors[0].message}
                )
            store.apply(session, report.resources)
        elif not row.manifest["spec"]["source"].get("store"):
            raise HTTPException(
                409,
                detail={
                    "error": "not_store",
                    "message": f"Secret `{name}` : sa source n'est pas `store`.",
                    "hint": "Passe sa source à `store: true` dans le manifeste, puis réessaie.",
                },
            )
        existing = S.value_info(session).get(name)
        if mode == "create" and existing is not None:
            raise HTTPException(
                409,
                detail={
                    "error": "exists",
                    "message": f"Secret `{name}` a déjà une valeur.",
                    "hint": f"gsn secret rotate {name}",
                },
            )
        if mode == "rotate" and existing is None:
            raise HTTPException(
                404,
                detail={
                    "error": "no_value",
                    "message": f"Secret `{name}` n'a pas encore de valeur.",
                    "hint": f"gsn secret create {name}",
                },
            )
        try:
            saved = S.set_value(session, master, name, value)
        except S.SecretError as exc:
            raise HTTPException(400, detail={"error": "bad_value", "message": str(exc)}) from exc
        from .audit import record

        record(
            session,
            "secret.write",
            actor="admin",
            target=f"Secret/{name}",
            action="created" if saved.version == 1 else "rotated",
            details={"version": saved.version},  # jamais la valeur
        )
        session.commit()
        ctx.materialize(session)
        return {
            "name": name,
            "version": saved.version,
            "rotatedAt": saved.rotated_at.isoformat() if saved.rotated_at else None,
        }


def startup(ctx: SecretsContext) -> None:
    with ctx.sessions() as session:
        try:
            ctx.materialize(session)
        except Exception:  # noqa: BLE001 - au démarrage, la base peut ne pas être prête
            log.exception("could not publish the secrets at startup")
