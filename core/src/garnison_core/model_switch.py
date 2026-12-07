"""Changer de modèle sans redéployer : par agent, par conversation, par run.

Le remplacement est gardé hors du manifeste (un `apply` ne l'efface pas, aucune recréation de
conteneur). La passerelle modèles choisit, dans l'ordre : le modèle imposé au run (conversation,
banc d'essai), celui de l'agent (`gsn set model`), puis celui du manifeste. Les secours du
manifeste restent valables. L'historique est traduit par la passerelle (translate.py) : une
conversation passe de Claude à Ollama sans perdre le fil.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .db import ChatSessionRow, ResourceRow, RunRow

KEYED = ("anthropic", "openai")  # fournisseurs qui exigent une clé


def label(m: dict[str, Any] | None) -> str | None:
    return f"{m['provider']}/{m['name']}" if m else None


def resolve(raw: Any, manifest_model: dict[str, Any]) -> dict[str, Any]:
    """`ollama/qwen2.5:3b` ou objet → {provider, name, secretRef, baseUrl}, clé héritée si possible.

    Sans `secretRef`, on reprend celle du modèle principal ou d'un secours du même fournisseur.
    """
    from .models import ModelRef, parse_model_ref

    try:
        ref = ModelRef.model_validate(parse_model_ref(raw)).model_dump()
    except (ValueError, ValidationError) as exc:
        msg = exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
        raise HTTPException(400, detail={"error": "bad_model", "message": msg}) from exc
    if not ref.get("secretRef"):
        same = [manifest_model, *(parse_model_ref(f) for f in manifest_model.get("fallback") or [])]
        for m in same:
            if m.get("provider") == ref["provider"] and m.get("secretRef"):
                ref["secretRef"] = m["secretRef"]
                break
    if not ref.get("baseUrl"):
        for m in [
            manifest_model,
            *(parse_model_ref(f) for f in manifest_model.get("fallback") or []),
        ]:
            if m.get("provider") == ref["provider"] and m.get("baseUrl"):
                ref["baseUrl"] = m["baseUrl"]
                break
    if ref["provider"] in KEYED and not ref.get("secretRef"):
        raise HTTPException(
            400,
            detail={
                "error": "missing_secret",
                "message": f"`{label(ref)}` demande une clé : préciser `secretRef` (gsn set model … --secret NOM).",
            },
        )
    return ref


def effective(
    session: Session, agent: ResourceRow, run_id: int | None
) -> tuple[dict[str, Any], str]:
    """Modèle principal à utiliser et son origine : run, agent ou manifeste."""
    model = agent.manifest["spec"]["model"]
    if run_id is not None:
        run = session.get(RunRow, run_id)
        if run is not None and run.model_override:
            return {**model, **run.model_override}, "run"
    if agent.model_override:
        return {**model, **agent.model_override}, "agent"
    return model, "manifest"


def _check_policy(session: Session, agent: ResourceRow, ref: dict[str, Any]) -> None:
    from .policies import matching, model_refusal

    refusal = model_refusal(matching(session, agent), ref["provider"], ref["name"])
    if refusal:
        raise HTTPException(403, detail={"error": "policy_denied", "message": refusal})


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    def agent_or_404(session: Session, name: str) -> ResourceRow:
        from .runs import agent_row

        row = agent_row(session, name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        return row

    @app.put("/v1/agents/{name}/model", dependencies=[admin])
    def set_agent_model(
        name: str, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Remplace le modèle d'un agent sans le redéployer (`model: null` revient au manifeste)."""
        from .audit import record

        row = agent_or_404(session, name)
        declared = row.manifest["spec"]["model"]
        before = label(row.model_override)
        if body.get("model") is None:
            row.model_override = None
        else:
            ref = resolve(body["model"], declared)
            _check_policy(session, row, ref)
            row.model_override = (
                None
                if label(ref) == label(declared)
                and ref.get("secretRef") == declared.get("secretRef")
                else ref
            )
        record(
            session, "agent.model_set", actor="admin", agent=name,
            target=label(row.model_override) or label(declared),
            details={"before": before or label(declared), "override": row.model_override is not None},
        )  # fmt: skip
        session.commit()
        return {"agent": name, "model": label(row.model_override or declared), "override": row.model_override,
                "declared": label(declared)}  # fmt: skip

    @app.put("/v1/sessions/{sid}/model", dependencies=[admin])
    def set_session_model(
        sid: int, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Modèle d'une conversation, effectif au tour suivant (`model: null` : celui de l'agent)."""
        from .audit import record

        cs = session.get(ChatSessionRow, sid)
        if cs is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Conversation #{sid} introuvable."}
            )
        row = agent_or_404(session, cs.agent)
        if body.get("model") is None:
            cs.model_override = None
        else:
            ref = resolve(body["model"], row.manifest["spec"]["model"])
            _check_policy(session, row, ref)
            cs.model_override = ref
        record(
            session, "session.model_set", actor="admin", agent=cs.agent,
            target=label(cs.model_override) or "modèle de l'agent", details={"session": sid},
        )  # fmt: skip
        session.commit()
        base, _ = effective(session, row, None)
        return {
            "session": sid,
            "model": label(cs.model_override or base),
            "override": cs.model_override,
        }
