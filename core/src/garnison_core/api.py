"""API HTTP du plan de contrôle (FastAPI)."""

import hmac
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from . import API_VERSION, __version__, store
from .db import ResourceRow, make_engine, make_sessionmaker
from .settings import Settings
from .validation import Issue, Report, validate_objects, validate_text

PLURALS = {"agents": "Agent", "tools": "Tool", "secrets": "Secret", "policies": "Policy"}
YAML_TYPES = ("application/yaml", "application/x-yaml", "text/yaml", "text/x-yaml")
MAX_BODY = 1_000_000


class ApiError(HTTPException):
    def __init__(self, status: int, error: str, message: str, **extra: Any):
        super().__init__(status, detail={"error": error, "message": message, **extra})


def _issue(i: Issue) -> dict[str, Any]:
    return {
        "severity": i.severity,
        "source": i.source,
        "line": i.line,
        "path": i.path,
        "message": i.message,
        "hint": i.hint,
    }


def _fallback_status(session: Session, agent: str) -> dict[str, Any] | None:
    """Secours en cours : dernière bascule non suivie d'un retour, dans les 24 dernières heures."""
    from datetime import timedelta

    from .db import AuditEventRow

    ev = session.scalar(
        select(AuditEventRow)
        .where(
            AuditEventRow.agent == agent,
            AuditEventRow.kind.in_(("model.fallback", "model.recovered")),
            AuditEventRow.ts > datetime.now(UTC) - timedelta(hours=24),
        )
        .order_by(AuditEventRow.id.desc())
        .limit(1)
    )
    if ev is None or ev.kind != "model.fallback":
        return None
    d = ev.details or {}
    keys = ("from", "to", "reason")
    return {**{k: d.get(k) for k in keys}, "since": _iso(ev.ts)}


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _summary(row: ResourceRow, session: Session | None = None, spent: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "kind": row.kind,
        "name": row.name,
        "labels": row.labels,
        "generation": row.generation,
        "createdAt": _iso(row.created_at),
        "updatedAt": _iso(row.updated_at),
    }
    spec = row.manifest["spec"]
    if row.kind == "Agent":
        model = {**spec["model"], **(row.model_override or {})}
        out["model"] = f"{model['provider']}/{model['name']}"
        if row.model_override:
            out["modelOverride"] = {
                "model": out["model"],
                "declared": f"{spec['model']['provider']}/{spec['model']['name']}",
            }
        out["tools"] = [t["ref"] for t in spec["tools"]]
        out["schedule"] = spec["trigger"]["schedule"]
        out["status"] = _status(row)
        if session is not None:
            from .budget import daily_cap, spent_today

            cap, source = daily_cap(session, row)
            today = spent if spent is not None else spent_today(session, row.name)
            out["budget"] = {
                "spentTodayEur": float(today),
                "maxCostPerDayEur": float(cap),
                "source": source,
                "pausedUntil": _iso(row.paused_until),
            }
            from .risk import score

            out["risk"] = score(session, row)
            out["status"]["riskScore"] = out["risk"]["grade"]
            out["fallback"] = _fallback_status(session, row.name)
    elif row.kind == "Tool":
        out["transport"] = spec["transport"]
        out["endpoint"] = spec["url"] or " ".join(spec["command"] or [])
    elif row.kind == "Secret":
        src = spec["source"]
        if src.get("store"):
            out["source"] = "store"
        else:
            out["source"] = f"env:{src['env']}" if src["env"] else f"file:{src['file']}"
        if session is not None:
            from .secrets_store import value_info

            info = value_info(session).get(row.name)
            out["value"] = (
                {
                    "version": info.version,
                    "createdAt": _iso(info.created_at),
                    "rotatedAt": _iso(info.rotated_at),
                }
                if info
                else None
            )
    elif row.kind == "Policy":
        out["selector"] = spec["selector"]
    return out


def _status(row: ResourceRow) -> dict[str, Any]:
    return {
        "phase": row.phase,
        "reason": row.phase_reason,
        "since": _iso(row.phase_changed_at),
    }


def _parse_selector(raw: str | None) -> dict[str, str] | None:
    if not raw:
        return None
    out: dict[str, str] = {}
    for part in raw.split(","):
        key, sep, value = part.partition("=")
        if not sep or not key.strip():
            raise ApiError(
                400,
                "bad_selector",
                f"Sélecteur invalide : `{part}`.",
                hint="Format : `cle=valeur,cle2=valeur2`.",
            )
        out[key.strip()] = value.strip()
    return out


def create_app(settings: Settings, engine: Engine | None = None) -> FastAPI:
    engine = engine or make_engine(settings.database_url)
    sessions: sessionmaker = make_sessionmaker(engine)
    bearer = HTTPBearer(auto_error=False)

    app = FastAPI(title="Garnison", version=__version__, docs_url="/docs", redoc_url=None)
    app.state.engine = engine
    from . import i18n

    i18n.install(app)

    @app.middleware("http")
    async def delegated_actor(request: Request, call_next):
        """X-Garnison-Actor (ex. mcp:claude), pris en compte seulement avec le jeton admin."""
        from .audit import ACTOR_RE, CURRENT_ACTOR

        actor = request.headers.get("x-garnison-actor", "")
        auth = request.headers.get("authorization", "")
        token = None
        if (
            actor
            and ACTOR_RE.match(actor)
            and auth.lower().startswith("bearer ")
            and hmac.compare_digest(auth[7:].strip().encode(), settings.admin_token.encode())
        ):
            token = CURRENT_ACTOR.set(actor)
        try:
            return await call_next(request)
        finally:
            if token is not None:
                CURRENT_ACTOR.reset(token)

    @app.exception_handler(HTTPException)
    async def _http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"error": "http", "message": str(exc.detail)}
        )
        return JSONResponse(detail, status_code=exc.status_code, headers=exc.headers)

    def require_admin(
        request: Request,
        creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        from .ui import session_ok

        if creds is not None and hmac.compare_digest(
            creds.credentials.encode(), settings.admin_token.encode()
        ):
            return
        # Tableau de bord : session cookie. Contre le CSRF, en plus de SameSite=Strict, toute
        # requête qui modifie quelque chose doit porter l'en-tête X-Garnison-UI.
        if creds is None and session_ok(request, settings.admin_token):
            if request.method in ("GET", "HEAD") or request.headers.get("x-garnison-ui") == "1":
                return
            raise HTTPException(
                403, detail={"error": "csrf", "message": "En-tête X-Garnison-UI manquant."}
            )
        raise HTTPException(
            401,
            detail={
                "error": "unauthorized",
                "message": "Jeton d'administration manquant ou invalide.",
                "hint": "En-tête `Authorization: Bearer <GARNISON_ADMIN_TOKEN>`.",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )

    def db() -> Iterator[Session]:
        with sessions() as session:
            yield session

    Admin = Depends(require_admin)
    DB = Annotated[Session, Depends(db)]

    def kind_for(plural: str) -> str:
        kind = PLURALS.get(plural)
        if kind is None:
            raise ApiError(
                404,
                "unknown_kind",
                f"Type de ressource inconnu : `{plural}`.",
                hint=f"Types : {', '.join(PLURALS)}.",
            )
        return kind

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except OperationalError:
            return JSONResponse(
                {"status": "degraded", "database": "unreachable", "version": __version__},
                status_code=503,
            )
        return JSONResponse({"status": "ok", "database": "ok", "version": __version__})

    @app.post("/v1/apply", dependencies=[Admin])
    async def apply_(
        request: Request,
        session: DB,
        dry_run: Annotated[bool, Query(alias="dryRun")] = False,
    ) -> dict[str, Any]:
        body = await request.body()
        if len(body) > MAX_BODY:
            raise ApiError(413, "too_large", "Requête trop volumineuse (1 Mo maximum).")
        report = _decode(request.headers.get("content-type", ""), body)
        if not report.ok:
            raise ApiError(
                422,
                "invalid",
                f"{len(report.errors)} erreur(s) de validation : rien n'a été appliqué.",
                issues=[_issue(i) for i in report.issues],
            )
        try:
            results = store.apply(session, report.resources)
            if not dry_run:
                from .audit import record

                for r in results:
                    if r.action != "unchanged":
                        record(
                            session,
                            "resource.apply",
                            actor="admin",
                            agent=r.name if r.kind == "Agent" else None,
                            target=f"{r.kind}/{r.name}",
                            action=r.action,
                            details={"generation": r.generation},
                        )
            if dry_run:
                session.rollback()
            else:
                session.commit()
                if any(r.kind in ("Tool", "Secret") for r in report.resources):
                    app.state.secrets.materialize(session)
        except IntegrityError as exc:
            session.rollback()
            raise ApiError(
                409, "conflict", "Apply concurrent sur la même ressource : réessaie."
            ) from exc
        return {
            "apiVersion": API_VERSION,
            "dryRun": dry_run,
            "results": [r.as_dict() for r in results],
            "warnings": [_issue(i) for i in report.warnings],
        }

    # Routes des runs : déclarées avant les routes génériques /v1/{plural}.
    from . import runs_api

    runs_api.register(app, Admin, db, sessions)
    from . import audit_api

    audit_api.register(app, Admin, db)

    from . import mcp_api, secrets_api

    secrets_ctx = secrets_api.SecretsContext(sessions)
    secrets_api.register(app, Admin, db, secrets_ctx)
    secrets_api.startup(secrets_ctx)

    signer = mcp_api.load_signer()
    mcp_api.register(app, Admin, app.state.agent_dep, db, signer)
    from . import approvals_api

    approvals_api.register(app, Admin, app.state.agent_dep, db, signer)
    from . import invoke_api

    invoke_api.register(app, Admin, db, sessions, settings.admin_token)
    from . import ui

    ui.register(app, Admin, db, sessions, settings.admin_token)
    from . import overview

    overview.register(app, Admin, db)
    from . import revisions_api

    revisions_api.register(app, Admin, db)
    from . import chat

    chat.register(app, Admin, db, sessions)
    from . import replay

    replay.register(app, Admin, db)
    from . import model_switch

    model_switch.register(app, Admin, db)
    from . import bench

    bench.register(app, Admin, db)
    from . import schedule, status_page

    schedule.register(app, Admin, db)
    status_page.register(app, Admin, db)
    from . import templates

    templates.register(app, Admin, db)

    @app.get("/v1/{plural}", dependencies=[Admin])
    def list_(
        plural: str, session: DB, selector: Annotated[str | None, Query()] = None
    ) -> dict[str, Any]:
        kind = kind_for(plural)
        rows = store.list_rows(session, kind, _parse_selector(selector))
        spent_map: dict[str, Any] = {}
        if kind == "Agent":
            from .budget import spent_by_agent

            spent_map = spent_by_agent(session)
        items = [
            _summary(r, session, spent_map.get(r.name, 0))
            if kind == "Agent"
            else _summary(r, session)
            if kind == "Secret"
            else _summary(r)
            for r in rows
        ]
        return {"kind": kind, "items": items}

    @app.get("/v1/{plural}/{name}", dependencies=[Admin])
    def get_(plural: str, name: str, session: DB) -> dict[str, Any]:
        kind = kind_for(plural)
        row = store.get_row(session, kind, name)
        if row is None:
            raise ApiError(404, "not_found", f"{kind} `{name}` introuvable.")
        out = _summary(row, session) if kind in ("Agent", "Secret") else _summary(row)
        if kind == "Agent":
            from .policies import effective

            out["effective"] = effective(session, row)
        out["manifest"] = row.manifest
        return out

    @app.delete("/v1/{plural}/{name}", dependencies=[Admin])
    def delete_(plural: str, name: str, session: DB) -> dict[str, Any]:
        kind = kind_for(plural)
        if not store.delete(session, kind, name):
            raise ApiError(404, "not_found", f"{kind} `{name}` introuvable.")
        if kind == "Agent":
            from .runs import revoke_agent_token

            revoke_agent_token(session, name)
        if kind == "Secret":
            from .secrets_store import delete_value

            delete_value(session, name)
        from .audit import record

        record(
            session,
            "resource.delete",
            actor="admin",
            agent=name if kind == "Agent" else None,
            target=f"{kind}/{name}",
            action="deleted",
        )
        session.commit()
        if kind == "Secret":
            app.state.secrets.materialize(session)
        return {"deleted": {"kind": kind, "name": name}}

    return app


def _decode(content_type: str, body: bytes) -> Report:
    ctype = content_type.split(";")[0].strip().lower()
    try:
        raw = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ApiError(400, "bad_encoding", "Le corps doit être encodé en UTF-8.") from exc
    if ctype in YAML_TYPES:
        return validate_text(raw, "<requête>", remote=True)
    if ctype in ("application/json", ""):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ApiError(
                400,
                "bad_json",
                f"JSON invalide : {exc.msg} (ligne {exc.lineno}).",
                hint="Pour envoyer du YAML, utilise `Content-Type: application/yaml`.",
            ) from exc
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data = data["items"]
        objects = data if isinstance(data, list) else [data]
        return validate_objects(objects, "<requête>", remote=True)
    raise ApiError(
        415,
        "unsupported_media_type",
        f"Type de contenu non pris en charge : `{ctype}`.",
        hint="Utilise `application/yaml` ou `application/json`.",
    )


__all__ = ["create_app", "PLURALS"]
