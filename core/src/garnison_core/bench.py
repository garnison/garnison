"""Banc d'essai : la même tâche, plusieurs modèles, un verdict.

Un run par modèle (trigger « bench »), exécuté par l'agent sous ses règles habituelles (outils,
policies, budget) ; seul le modèle change (runs.model_override, appliqué par la passerelle).
Mesures : réussite, coût, latence, tokens, appels d'outils. Le verdict désigne le moins cher
qui réussit (à coût égal, le plus rapide).

Tâche :
    input: "Combien de cibles Prometheus sont up ?"
    expect:                      # facultatif : sans attente, réussir = finir sans erreur
      contains: ["prometheus"]   # chaque texte doit figurer dans la réponse (sans casse)
      notContains: ["erreur"]
      regex: "\\b4\\b"
      maxToolCalls: 10

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import re
from collections.abc import Callable, Iterator
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import BenchRow, RunRow

MAX_MODELS = 8
DONE = ("succeeded", "failed", "cancelled")


def check_task(task: Any) -> dict[str, Any]:
    if (
        not isinstance(task, dict)
        or not isinstance(task.get("input"), str)
        or not task["input"].strip()
    ):
        raise HTTPException(
            400,
            detail={"error": "bad_task", "message": "La tâche demande un champ `input` (texte)."},
        )
    expect = task.get("expect") or {}
    if not isinstance(expect, dict):
        raise HTTPException(
            400, detail={"error": "bad_task", "message": "`expect` : objet attendu."}
        )
    unknown = set(expect) - {"contains", "notContains", "regex", "maxToolCalls"}
    if unknown:
        raise HTTPException(
            400,
            detail={
                "error": "bad_task",
                "message": f"`expect` : clé(s) inconnue(s) {sorted(unknown)}.",
            },
        )
    if expect.get("regex"):
        try:
            re.compile(expect["regex"])
        except re.error as exc:
            raise HTTPException(
                400, detail={"error": "bad_task", "message": f"`expect.regex` invalide : {exc}"}
            ) from exc
    return {"name": task.get("name"), "input": task["input"], "expect": expect}


def verdict(run: RunRow, expect: dict[str, Any]) -> tuple[bool | None, str]:
    """(réussi ?, pourquoi) ; None tant que le run n'est pas fini."""
    if run.status not in DONE:
        return None, "en cours" if run.status == "running" else "en file"
    if run.status != "succeeded":
        return False, run.error or run.status
    out = (run.output or "").lower()
    for t in expect.get("contains") or []:
        if str(t).lower() not in out:
            return False, f"« {t} » absent de la réponse"
    for t in expect.get("notContains") or []:
        if str(t).lower() in out:
            return False, f"« {t} » présent dans la réponse"
    if expect.get("regex") and not re.search(expect["regex"], run.output or "", re.IGNORECASE):
        return False, f"motif `{expect['regex']}` introuvable"
    limit = expect.get("maxToolCalls")
    if limit is not None and (run.tool_calls or 0) > limit:
        return False, f"{run.tool_calls} appels d'outils (> {limit})"
    return True, "réussi"


def view(session: Session, b: BenchRow) -> dict[str, Any]:
    runs = {r.id: r for r in session.scalars(select(RunRow).where(RunRow.bench_id == b.id))}
    rows = []
    for m in b.models:
        run = runs.get(m["runId"])
        if run is None:
            continue
        ok, why = verdict(run, b.task.get("expect") or {})
        latency = (
            int((run.finished_at - run.started_at).total_seconds() * 1000)
            if run.finished_at and run.started_at
            else None
        )
        rows.append({
            "model": m["model"], "runId": run.id, "status": run.status, "success": ok, "reason": why,
            "costEur": float(run.cost_eur or 0), "latencyMs": latency,
            "inputTokens": run.input_tokens or 0, "outputTokens": run.output_tokens or 0,
            "tokens": (run.input_tokens or 0) + (run.output_tokens or 0), "toolCalls": run.tool_calls or 0,
            "output": run.output,
        })  # fmt: skip
    done = all(r["status"] in DONE for r in rows)
    winners = sorted(
        (r for r in rows if r["success"]),
        key=lambda r: (r["costEur"], r["latencyMs"] if r["latencyMs"] is not None else 1e12),
    )
    return {
        "id": b.id, "agent": b.agent, "task": b.task, "createdAt": b.created_at.isoformat() if b.created_at else None,
        "createdBy": b.created_by, "done": done, "results": rows,
        "winner": winners[0]["model"] if done and winners else None,
    }  # fmt: skip


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    @app.post("/v1/agents/{name}/bench", dependencies=[admin])
    def start(name: str, session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Lance la même tâche sur plusieurs modèles (un run chacun, dans l'ordre donné)."""
        from . import runs as R
        from .audit import CURRENT_ACTOR, record
        from .model_switch import _check_policy, label, resolve

        row = R.agent_row(session, name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        if row.phase == "paused":
            raise HTTPException(
                409,
                detail={"error": "agent_paused", "message": f"Agent en pause : {row.phase_reason}"},
            )
        task = check_task(body.get("task"))
        models = body.get("models")
        if not isinstance(models, list) or not 1 <= len(models) <= MAX_MODELS:
            raise HTTPException(
                400,
                detail={"error": "bad_models", "message": f"`models` : 1 à {MAX_MODELS} modèles."},
            )
        refs = []
        for m in models:
            ref = resolve(m, row.manifest["spec"]["model"])
            _check_policy(session, row, ref)
            refs.append(ref)
        b = BenchRow(agent=name, task=task, models=[], created_by=CURRENT_ACTOR.get() or "admin")
        session.add(b)
        session.flush()
        entries = []
        for ref in refs:
            run = R.create_run(session, name, "bench", input=task["input"])
            run.model_override, run.model, run.bench_id = ref, label(ref), b.id
            entries.append({"model": label(ref), "runId": run.id})
        b.models = entries
        record(
            session, "bench.started", actor="admin", agent=name, target=f"bench/{b.id}",
            details={"models": [e["model"] for e in entries], "runs": [e["runId"] for e in entries]},
        )  # fmt: skip
        session.commit()
        return view(session, b)

    @app.get("/v1/benches", dependencies=[admin])
    def list_benches(session: DB, agent: str | None = None) -> dict[str, Any]:
        """Bancs d'essai, le plus récent d'abord (avec leurs résultats)."""
        q = select(BenchRow).order_by(BenchRow.id.desc()).limit(50)
        if agent:
            q = q.where(BenchRow.agent == agent)
        return {"items": [view(session, b) for b in session.scalars(q)]}

    @app.get("/v1/benches/{bench_id}", dependencies=[admin])
    def get_bench(bench_id: int, session: DB) -> dict[str, Any]:
        """Résultats d'un banc d'essai : par modèle, réussite, coût, latence, tokens, outils ; verdict."""
        b = session.get(BenchRow, bench_id)
        if b is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Banc #{bench_id} introuvable."}
            )
        return view(session, b)
