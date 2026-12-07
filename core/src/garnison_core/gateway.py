"""Passerelle modèles : le seul composant qui détient les clés et qui appelle les fournisseurs.

Les agents l'appellent comme s'ils appelaient le fournisseur :
- Anthropic : POST /anthropic/v1/messages (SDK `anthropic` avec base_url) ;
- OpenAI et compatibles (Ollama, vLLM) : POST /openai/v1/chat/completions.

Le « api key » envoyé par l'agent est son jeton Garnison, jamais une vraie clé.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import json
import logging
import os
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx2 as httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from . import __version__
from .audit import record
from .budget import daily_cap, local_day, pause_for_budget, spent_today
from .db import ModelUsageRow, RunRow, make_engine, make_sessionmaker
from .pricing import FREE_PROVIDERS, Usage, cost_eur, format_eur
from .runs import agent_row, verify_agent_token
from .store import get_row
from .translate import family_of, request_for, response_for

log = logging.getLogger("garnison.gateway")

# Statuts qui déclenchent la bascule vers un secours : clé refusée, modèle absent, saturation,
# panne. Une requête invalide (400, 413, 422) échouerait aussi ailleurs : pas de bascule.
RETRYABLE = {401, 403, 404, 408, 409, 429, 500, 502, 503, 504, 529}
ANTHROPIC_UPSTREAM = "https://api.anthropic.com"
OPENAI_UPSTREAM = "https://api.openai.com/v1"
ANTHROPIC_FAMILY = ("anthropic",)
OPENAI_FAMILY = ("openai", "ollama", "vllm")
PASS_HEADERS = ("request-id", "x-request-id", "anthropic-organization-id", "retry-after")


class GatewayError(Exception):
    def __init__(self, status: int, kind: str, message: str, agent: str | None = None):
        super().__init__(message)
        self.status, self.kind, self.agent = status, kind, agent


def _error(family: str, exc: GatewayError) -> JSONResponse:
    if family == "anthropic":
        body = {"type": "error", "error": {"type": exc.kind, "message": str(exc)}}
    else:
        body = {"error": {"type": exc.kind, "message": str(exc), "code": exc.kind}}
    return JSONResponse(body, status_code=exc.status)


def _label(m: dict[str, Any]) -> str:
    return f"{m['provider']}/{m['name']}"


def _token(request: Request) -> str | None:
    key = request.headers.get("x-api-key")
    if key:
        return key
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else None


def _usage(family: str, data: dict[str, Any]) -> Usage:
    u = data.get("usage") or {}
    if family == "anthropic":
        return Usage(
            input_tokens=int(u.get("input_tokens") or 0),
            output_tokens=int(u.get("output_tokens") or 0),
            cache_write_tokens=int(u.get("cache_creation_input_tokens") or 0),
            cache_read_tokens=int(u.get("cache_read_input_tokens") or 0),
        )
    return Usage(
        input_tokens=int(u.get("prompt_tokens") or 0),
        output_tokens=int(u.get("completion_tokens") or 0),
    )


def create_gateway(
    database_url: str,
    *,
    engine: Engine | None = None,
    http: httpx.AsyncClient | None = None,
    environ: Mapping[str, str] | None = None,
    anthropic_upstream: str | None = None,
    openai_upstream: str | None = None,
    jwks_path: str | None = None,
    accept_agent_token: bool | None = None,
) -> FastAPI:
    engine = engine or make_engine(database_url)
    sessions = make_sessionmaker(engine)
    env = environ if environ is not None else os.environ
    from pathlib import Path

    from .mcpgw import MODELS_AUDIENCE, JwksVerifier

    jwks = jwks_path or env.get("GARNISON_MCP_JWKS_FILE")
    verifier = JwksVerifier(Path(jwks), MODELS_AUDIENCE) if jwks else None
    # Le jeton durable de l'agent (bootstrap) n'est plus accepté pour les modèles, sauf
    # activation explicite : seul le JWT court (1 h, audience garnison-models) l'est.
    if accept_agent_token is None:
        accept_agent_token = env.get("GARNISON_GATEWAY_ACCEPT_AGENT_TOKEN", "false") == "true"
    upstream_a = (
        anthropic_upstream or env.get("GARNISON_ANTHROPIC_UPSTREAM") or ANTHROPIC_UPSTREAM
    ).rstrip("/")
    upstream_o = (openai_upstream or env.get("GARNISON_OPENAI_UPSTREAM") or OPENAI_UPSTREAM).rstrip(
        "/"
    )
    client = http or httpx.AsyncClient(timeout=httpx.Timeout(600.0, connect=10.0))

    fallback_timeout = float(env.get("GARNISON_FALLBACK_TIMEOUT_S", "120"))
    # agent → {idx, until, reason} : secours en cours (mémoire du processus ; un redémarrage
    # fait simplement réessayer le principal).
    fallback_state: dict[str, dict[str, Any]] = {}

    def candidates(
        session: Session, agent, model: dict[str, Any], run_id: int | None
    ) -> list[dict]:
        """Modèle principal (éventuellement remplacé) puis secours autorisés par les policies."""
        from .models import parse_model_ref
        from .policies import matching, model_refusal

        primary = {k: model.get(k) for k in ("provider", "name", "secretRef", "baseUrl")}
        out = [primary]
        pols = matching(session, agent)
        for raw in model.get("fallback") or []:
            ref = parse_model_ref(raw)
            if model_refusal(pols, ref["provider"], ref["name"]) is None:
                out.append({k: ref.get(k) for k in ("provider", "name", "secretRef", "baseUrl")})
        return out

    app = FastAPI(title="Garnison — passerelle", version=__version__, docs_url=None, redoc_url=None)
    from . import i18n

    i18n.install(app)

    app.state.fallback_state = fallback_state  # lu par les tests

    @app.get("/healthz")
    def healthz() -> JSONResponse:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except OperationalError:
            return JSONResponse({"status": "degraded", "database": "unreachable"}, status_code=503)
        return JSONResponse({"status": "ok", "database": "ok", "version": __version__})

    def _secret_value(session: Session, ref: str | None) -> str | None:
        if not ref:
            return None
        secret = get_row(session, "Secret", ref)
        if secret is None:
            raise GatewayError(502, "secret_missing", f"Secret `{ref}` introuvable.")
        source = secret.manifest["spec"]["source"]
        if source.get("store"):
            from .secrets_store import MasterKey, SecretError, get_value

            try:
                master = MasterKey.from_env(create=False)
                value = get_value(session, master, ref) if master else None
            except SecretError as exc:
                raise GatewayError(502, "secret_unavailable", str(exc)) from exc
            if not value:
                raise GatewayError(
                    502,
                    "secret_missing",
                    f"Secret `{ref}` sans valeur : gsn secret create {ref}.",
                )
            return value
        var = source.get("env")
        if not var:
            raise GatewayError(
                502,
                "secret_unsupported",
                f"Secret `{ref}` : seule une source `env:` est prise en charge.",
            )
        value = env.get(var)
        if not value:
            raise GatewayError(
                502,
                "secret_missing",
                f"Secret `{ref}` : variable `{var}` absente côté passerelle (secrets.env).",
            )
        return value

    def _authorize(session: Session, request: Request, family: str, body: dict[str, Any]):
        token = _token(request)
        name = None
        if token and token.startswith("eyJ") and verifier is not None:
            name = verifier.subject(token)
        elif token and accept_agent_token:
            name = verify_agent_token(session, token)
        if name is None:
            raise GatewayError(401, "authentication_error", "Jeton d'agent manquant ou invalide.")
        agent = agent_row(session, name)
        if agent is None:
            raise GatewayError(401, "authentication_error", f"Agent `{name}` supprimé.")
        try:
            return _authorize_agent(session, request, family, body, agent)
        except GatewayError as exc:
            exc.agent = name
            raise

    def _authorize_agent(session: Session, request: Request, family: str, body, agent):
        name = agent.name
        model = agent.manifest["spec"]["model"]
        allowed = ANTHROPIC_FAMILY if family == "anthropic" else OPENAI_FAMILY
        if model["provider"] not in allowed:
            raise GatewayError(
                403,
                "permission_error",
                f"Fournisseur non autorisé pour cet agent (déclaré : {model['provider']}).",
            )
        if body.get("model") != model["name"]:
            raise GatewayError(
                403,
                "permission_error",
                f"Modèle `{body.get('model')}` non autorisé : l'agent a déclaré `{model['name']}`.",
            )
        from .models import parse_model_ref
        from .policies import matching, model_refusal

        refusal = model_refusal(matching(session, agent), model["provider"], model["name"])
        if refusal:
            raise GatewayError(403, "permission_error", refusal)
        run_id = None
        raw_run = request.headers.get("x-garnison-run")
        if raw_run and raw_run.isdigit():
            run = session.get(RunRow, int(raw_run))
            if run is not None and run.agent == name and run.status == "running":
                run_id = run.id
        # Modèle effectif : imposé au run, remplacé sur l'agent (gsn set model), ou déclaré.
        from .model_switch import effective

        model, origin = effective(session, agent, run_id)
        if origin != "manifest":
            refusal = model_refusal(matching(session, agent), model["provider"], model["name"])
            if refusal:
                raise GatewayError(403, "permission_error", refusal)
        if body.get("stream"):
            raise GatewayError(
                400, "invalid_request_error", "Le streaming n'est pas encore pris en charge."
            )
        if agent.phase == "paused":
            raise GatewayError(402, "budget_exceeded", agent.phase_reason or "Agent en pause.")
        cap, source = daily_cap(session, agent)
        spent = spent_today(session, name)
        free_fallback = any(
            parse_model_ref(f)["provider"] in FREE_PROVIDERS for f in model.get("fallback") or []
        )
        over_budget = spent >= cap and free_fallback and model["provider"] not in FREE_PROVIDERS
        if spent >= cap and not over_budget:
            pause_for_budget(agent, spent, cap)
            record(
                session,
                "agent.pause",
                actor="system:gateway",
                agent=name,
                action="budget",
                details={"spentEur": float(spent), "capEur": float(cap)},
            )
            session.commit()
            raise GatewayError(
                402, "budget_exceeded", agent.phase_reason or "Budget du jour atteint."
            )
        return agent, model, cap, source, run_id, over_budget

    def _send_target(
        provider: str, model: dict[str, Any], key: str | None, fam: str, request: Request
    ):
        if fam == "anthropic":
            headers = {
                "x-api-key": key or "",
                "anthropic-version": request.headers.get("anthropic-version", "2023-06-01"),
                "content-type": "application/json",
            }
            if request.headers.get("anthropic-beta") and family_of_request(request) == "anthropic":
                headers["anthropic-beta"] = request.headers["anthropic-beta"]
            return f"{upstream_a}/v1/messages", headers
        if provider == "openai":
            base = model.get("baseUrl") or upstream_o
        else:
            base = (model.get("baseUrl") or "http://ollama:11434").rstrip("/")
            base = base if base.endswith("/v1") else f"{base}/v1"
        headers = {"content-type": "application/json"}
        if key:
            headers["authorization"] = f"Bearer {key}"
        return f"{base.rstrip('/')}/chat/completions", headers

    def family_of_request(request: Request) -> str:
        return "anthropic" if request.url.path.startswith("/anthropic") else "openai"

    def _audit(kind: str, **kw):
        with sessions() as session:
            record(session, kind, **kw)
            session.commit()

    def _switch(name: str, chain: list[dict], src: int, dst: int, reason: str, retry_after: int):
        """Bascule vers le secours suivant : notée dans l'audit, mémorisée jusqu'au réessai."""
        fallback_state[name] = {"idx": dst, "until": time.time() + retry_after, "reason": reason}
        _audit(
            "model.fallback", actor="system:gateway", agent=name,
            target=f"{_label(chain[src])} → {_label(chain[dst])}", action="error",
            details={"reason": reason, "from": _label(chain[src]), "to": _label(chain[dst]), "retryAfter": retry_after},
        )  # fmt: skip
        log.warning(
            "agent/%s: %s %s, switching to %s",
            name,
            _label(chain[src]),
            reason,
            _label(chain[dst]),
        )

    async def _forward(request: Request, family: str) -> Response:
        try:
            body = json.loads(await request.body() or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return _error(
                family, GatewayError(400, "invalid_request_error", "Corps JSON invalide.")
            )

        with sessions() as session:
            try:
                agent, model, cap, source, run_id, over_budget = _authorize(
                    session, request, family, body
                )
                chain = candidates(session, agent, model, run_id)
            except GatewayError as exc:
                if exc.agent:
                    record(
                        session,
                        "model.call",
                        actor=f"agent:{exc.agent}",
                        agent=exc.agent,
                        target=str(body.get("model")),
                        action=family,
                        result="denied",
                        details={"status": exc.status, "reason": exc.kind, "message": str(exc)},
                    )
                    session.commit()
                return _error(family, exc)
            name = agent.name
            retry_after = int(model.get("fallbackRetryAfter") or 300)

        # Ordre d'essai : le principal, puis les secours. Après une bascule, on reste sur le
        # secours jusqu'à `fallbackRetryAfter`, puis on réessaie le principal.
        now = time.time()
        state = fallback_state.get(name)
        if over_budget:
            order = [i for i, c in enumerate(chain) if c["provider"] in FREE_PROVIDERS]
        else:
            start = (
                state["idx"]
                if state and state["reason"] != "budget" and now < state["until"]
                else 0
            )
            order = list(range(min(start, len(chain) - 1), len(chain)))
        if over_budget and (state is None or state["reason"] != "budget"):
            fallback_state[name] = {"idx": order[0], "until": now + retry_after, "reason": "budget"}
            _audit(
                "model.fallback", actor="system:gateway", agent=name,
                target=f"{_label(chain[0])} → {_label(chain[order[0]])}", action="budget",
                details={"reason": "budget", "from": _label(chain[0]), "to": _label(chain[order[0]])},
            )  # fmt: skip

        upstream = None
        failure: str | None = None
        for pos, idx in enumerate(order):
            cand = chain[idx]
            provider, fam = cand["provider"], family_of(cand["provider"])
            last = pos == len(order) - 1
            try:
                with sessions() as session:
                    key = _secret_value(session, cand.get("secretRef"))
            except GatewayError as exc:
                failure, upstream = f"secret : {exc}", None
                if last:
                    return _error(family, exc)
                _switch(name, chain, idx, order[pos + 1], failure, retry_after)
                continue
            url, headers = _send_target(provider, cand, key, fam, request)
            payload = request_for(body, family, fam, cand["name"])
            started = time.monotonic()
            try:
                upstream = await client.post(
                    url, content=json.dumps(payload), headers=headers,
                    timeout=httpx.USE_CLIENT_DEFAULT if last else httpx.Timeout(fallback_timeout, connect=10.0),
                )  # fmt: skip
            except httpx.HTTPError as exc:
                failure = f"injoignable ({type(exc).__name__})"
                upstream = None
                if last:
                    return _error(
                        family,
                        GatewayError(
                            502, "api_error", f"Fournisseur {provider} injoignable : {exc}"
                        ),
                    )
                _switch(name, chain, idx, order[pos + 1], failure, retry_after)
                continue
            elapsed_ms = int((time.monotonic() - started) * 1000)
            if upstream.status_code in RETRYABLE and not last:
                failure = f"HTTP {upstream.status_code}"
                _audit(
                    "model.call", actor=f"agent:{name}", agent=name,
                    target=f"{provider}/{cand['name']}", action=family, result="failed",
                    duration_ms=elapsed_ms, run_id=run_id, details={"status": upstream.status_code},
                )  # fmt: skip
                _switch(name, chain, idx, order[pos + 1], failure, retry_after)
                continue
            break
        assert upstream is not None
        model = cand  # modèle réellement utilisé
        primary = chain[0]
        if idx == 0 and state is not None and upstream.status_code == 200:
            fallback_state.pop(name, None)
            _audit(
                "model.recovered", actor="system:gateway", agent=name,
                target=_label(primary), details={"from": _label(chain[state["idx"]])},
            )  # fmt: skip

        out_headers = {h: upstream.headers[h] for h in PASS_HEADERS if h in upstream.headers}
        if upstream.status_code != 200:
            _audit(
                "model.call", actor=f"agent:{name}", agent=name,
                target=f"{provider}/{model['name']}", action=family, result="failed",
                duration_ms=elapsed_ms, run_id=run_id, details={"status": upstream.status_code},
            )  # fmt: skip
            if fam != family:  # erreur d'un autre format : on la redit dans celui du runtime
                try:
                    msg = json.dumps(upstream.json(), ensure_ascii=False)[:500]
                except ValueError:
                    msg = upstream.text[:500]
                return _error(
                    family,
                    GatewayError(upstream.status_code, "api_error", f"{provider} : {msg}"),
                )
            return Response(
                content=upstream.content,
                status_code=upstream.status_code,
                media_type=upstream.headers.get("content-type", "application/json"),
                headers=out_headers,
            )
        try:
            data = upstream.json()
        except ValueError:
            data = {}
        usage = _usage(fam, data)
        cost, known = cost_eur(provider, model["name"], usage)
        with sessions() as session:
            session.add(
                ModelUsageRow(
                    day=local_day(),
                    agent=name,
                    run_id=run_id,
                    provider=provider,
                    model=model["name"],
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                    cost_eur=cost,
                    price_known=known,
                )
            )
            if run_id is not None:
                run = session.get(RunRow, run_id)
                run.cost_eur = (run.cost_eur or Decimal(0)) + cost
            session.flush()
            spent = spent_today(session, name)
            agent = agent_row(session, name)
            details = {
                "inputTokens": usage.input_tokens,
                "outputTokens": usage.output_tokens,
                "cacheReadTokens": usage.cache_read_tokens,
                "cacheWriteTokens": usage.cache_write_tokens,
                "priceKnown": known,
                "requestId": upstream.headers.get("request-id"),
            }
            if idx != 0:
                details["fallbackFor"] = _label(primary)
            record(
                session,
                "model.call",
                actor=f"agent:{name}",
                agent=name,
                target=f"{provider}/{model['name']}",
                action=family,
                cost_eur=cost,
                duration_ms=elapsed_ms,
                run_id=run_id,
                details=details,
            )
            free_left = any(c["provider"] in FREE_PROVIDERS for c in chain)
            if agent is not None and spent >= cap and agent.phase != "paused" and not free_left:
                pause_for_budget(agent, spent, cap, datetime.now(UTC))
                record(
                    session,
                    "agent.pause",
                    actor="system:gateway",
                    agent=name,
                    action="budget",
                    details={"spentEur": float(spent), "capEur": float(cap)},
                )
                log.warning("agent/%s paused: %s", name, agent.phase_reason)
            session.commit()
        if not known:
            log.warning(
                "unknown price for %s/%s: counted at the safe rate", provider, model["name"]
            )
        log.info(
            "agent/%s %s/%s: %s tokens, %s (day: %s / %s, cap %s)",
            name,
            provider,
            model["name"],
            usage.prompt_tokens + usage.output_tokens,
            format_eur(cost),
            format_eur(spent),
            format_eur(cap),
            source,
        )
        if fam != family:
            data = response_for(data, fam, family, body.get("model") or model["name"])
            return Response(
                content=json.dumps(data, ensure_ascii=False),
                status_code=200,
                media_type="application/json",
                headers=out_headers,
            )
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
            headers=out_headers,
        )

    @app.post("/anthropic/v1/messages")
    async def anthropic_messages(request: Request) -> Response:
        return await _forward(request, "anthropic")

    @app.post("/openai/v1/chat/completions")
    async def openai_chat(request: Request) -> Response:
        return await _forward(request, "openai")

    return app
