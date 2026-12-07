"""Exécutions d'agents : création, prise en charge par le worker, événements, planification."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .db import AgentTokenRow, ResourceRow, RunCheckpointRow, RunEventRow, RunRow

MAX_OUTPUT_CHARS = 100_000
MAX_EVENT_CHARS = 4_000
TOKEN_PREFIX = "gsa"


class RunError(Exception):
    def __init__(self, status: int, error: str, message: str):
        super().__init__(message)
        self.status, self.error = status, error


def _now() -> datetime:
    return datetime.now(UTC)


def _cut(text: str | None, limit: int) -> str | None:
    if text is None or len(text) <= limit:
        return text
    return text[: limit - 20] + "\n… (tronqué)"


def agent_row(session: Session, name: str) -> ResourceRow | None:
    return session.scalars(
        select(ResourceRow).where(ResourceRow.kind == "Agent", ResourceRow.name == name)
    ).one_or_none()


# --- Création et lecture --------------------------------------------------------------


def create_run(
    session: Session,
    agent: str,
    trigger: str,
    input: str | None = None,
    scheduled_for: datetime | None = None,
) -> RunRow:
    row = agent_row(session, agent)
    if row is None:
        raise RunError(404, "not_found", f"Agent `{agent}` introuvable.")
    run = RunRow(
        agent=agent,
        generation=row.generation,
        trigger=trigger,
        status="queued",
        input=input,
        scheduled_for=scheduled_for,
        model=f"{row.manifest['spec']['model']['provider']}/{row.manifest['spec']['model']['name']}",
    )
    session.add(run)
    session.flush()
    return run


def list_runs(session: Session, agent: str | None = None, limit: int = 20) -> list[RunRow]:
    stmt = select(RunRow).order_by(RunRow.id.desc()).limit(min(max(limit, 1), 200))
    if agent:
        stmt = stmt.where(RunRow.agent == agent)
    return list(session.scalars(stmt))


def get_run(session: Session, run_id: int) -> RunRow | None:
    return session.get(RunRow, run_id)


def latest_run(session: Session, agent: str) -> RunRow | None:
    return session.scalars(
        select(RunRow).where(RunRow.agent == agent).order_by(RunRow.id.desc()).limit(1)
    ).one_or_none()


def events_after(
    session: Session, run_id: int, after: int = 0, limit: int = 500
) -> list[RunEventRow]:
    return list(
        session.scalars(
            select(RunEventRow)
            .where(RunEventRow.run_id == run_id, RunEventRow.id > after)
            .order_by(RunEventRow.id)
            .limit(limit)
        )
    )


def cancel_run(session: Session, run: RunRow) -> None:
    if run.status in ("succeeded", "failed", "cancelled"):
        raise RunError(
            409, "already_finished", f"Le run #{run.id} est déjà terminé ({run.status})."
        )
    if run.status == "running":
        raise RunError(
            409,
            "running",
            f"Le run #{run.id} est en cours : l'arrêt en cours d'exécution arrive plus tard.",
        )
    run.status = "cancelled"
    run.finished_at = _now()
    run.error = "Annulé avant son démarrage."


# --- Côté worker ----------------------------------------------------------------------


def claim_next(session: Session, agent: str) -> RunRow | None:
    """Le worker de l'agent demande du travail : il prend le plus ancien run en attente.

    Un seul worker tourne par agent. S'il demande du travail alors qu'un run est encore
    « running », c'est qu'il a redémarré au milieu : ce run est marqué en échec.
    """
    for stale in session.scalars(
        select(RunRow).where(RunRow.agent == agent, RunRow.status == "running")
    ):
        interrupt_run(session, stale, "le worker a redémarré pendant l'exécution")
    run = session.scalars(
        select(RunRow)
        .where(RunRow.agent == agent, RunRow.status == "queued")
        .order_by(RunRow.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).one_or_none()
    if run is None:
        return None
    run.status = "running"
    if run.started_at is None or not run.resumes:
        run.started_at = _now()
    session.flush()
    return run


# --- Checkpoints et reprise -------------------------------------------------------------

MAX_CHECKPOINT_BYTES = 8_000_000


def checkpoint_spec(session: Session, agent: str) -> dict[str, Any]:
    row = agent_row(session, agent)
    spec = (row.manifest["spec"].get("checkpoint") if row else None) or {}
    return {
        "every": spec.get("every", "tool_call"),
        "retain": spec.get("retain", 10),
        "maxResumes": spec.get("maxResumes", 3),
    }


def latest_checkpoint(session: Session, run_id: int) -> RunCheckpointRow | None:
    return session.scalars(
        select(RunCheckpointRow)
        .where(RunCheckpointRow.run_id == run_id)
        .order_by(RunCheckpointRow.seq.desc())
        .limit(1)
    ).one_or_none()


def save_checkpoint(session: Session, run: RunRow, body: dict[str, Any]) -> RunCheckpointRow:
    import json

    if run.status != "running":
        raise RunError(409, "not_running", f"Le run #{run.id} n'est pas en cours ({run.status}).")
    state = body.get("state")
    if not isinstance(state, dict):
        raise RunError(400, "bad_state", "`state` doit être un objet JSON.")
    raw = json.dumps(state, ensure_ascii=False)
    if "\\u0000" in raw:  # PostgreSQL refuse \u0000 en JSONB (sortie d'outil binaire…)
        raw = raw.replace("\\u0000", "\\ufffd")
        state = json.loads(raw)
    size = len(raw.encode())
    if size > MAX_CHECKPOINT_BYTES:
        raise RunError(413, "too_large", f"Checkpoint trop gros ({size} octets).")
    last = latest_checkpoint(session, run.id)
    usage = body.get("usage") or {}
    row = RunCheckpointRow(
        run_id=run.id,
        seq=(last.seq + 1) if last else 1,
        kind=str(body.get("kind") or "step")[:16],
        step=int(body.get("step") or 0),
        input_tokens=int(usage.get("inputTokens") or 0),
        output_tokens=int(usage.get("outputTokens") or 0),
        tool_calls=int(usage.get("toolCalls") or 0),
        size_bytes=size,
        state=state,
    )
    session.add(row)
    session.flush()
    retain = checkpoint_spec(session, run.agent)["retain"]
    old = session.scalars(
        select(RunCheckpointRow.id)
        .where(RunCheckpointRow.run_id == run.id)
        .order_by(RunCheckpointRow.seq.desc())
        .offset(retain)
    ).all()
    if old:
        from sqlalchemy import delete

        session.execute(delete(RunCheckpointRow).where(RunCheckpointRow.id.in_(old)))
    return row


def interrupt_run(session: Session, run: RunRow, why: str) -> bool:
    """Un run dont le conteneur a disparu. Remis en file depuis son dernier checkpoint si
    l'agent le permet (checkpoints actifs, reprises restantes) ; sinon, en échec.
    Renvoie True s'il sera repris."""
    from .audit import record

    spec = checkpoint_spec(session, run.agent)
    last = latest_checkpoint(session, run.id)
    resumable = spec["every"] != "manual" and run.resumes < spec["maxResumes"]
    if resumable:
        run.status = "queued"
        run.resumes += 1
        run.resume_from = last.seq if last else None
        where = f"checkpoint #{last.seq}" if last else "début (aucun checkpoint encore)"
        run.error = f"Interrompu ({why}) ; reprise n° {run.resumes} depuis : {where}."
    else:
        run.status = "failed"
        run.finished_at = _now()
        reason = (
            "checkpoints désactivés (checkpoint.every: manual)"
            if spec["every"] == "manual"
            else f"reprises épuisées ({spec['maxResumes']})"
        )
        run.error = f"Interrompu ({why}) ; pas de reprise : {reason}."
    record(
        session,
        "run.interrupted",
        actor="system:reconciler",
        agent=run.agent,
        run_id=run.id,
        result="ok" if resumable else "failed",
        action="requeued" if resumable else "failed",
        cost_eur=run.cost_eur,
        details={"reason": why, "resumeFrom": run.resume_from, "resumes": run.resumes},
    )
    session.flush()
    return resumable


def requeue_from(session: Session, run: RunRow, seq: int | None) -> None:
    """`gsn resume --from N` : relance un run (en file ou terminé en échec) depuis le
    checkpoint N (None : le dernier)."""
    if run.status not in ("queued", "failed", "cancelled"):
        raise RunError(
            409, "bad_status", f"Le run #{run.id} est {run.status} : impossible de le reprendre."
        )
    if seq is None:
        last = latest_checkpoint(session, run.id)
        if last is None:
            raise RunError(404, "no_checkpoint", f"Le run #{run.id} n'a aucun checkpoint.")
        seq = last.seq
    exists = session.scalars(
        select(RunCheckpointRow.id).where(
            RunCheckpointRow.run_id == run.id, RunCheckpointRow.seq == seq
        )
    ).first()
    if exists is None:
        raise RunError(
            404,
            "no_checkpoint",
            f"Checkpoint #{seq} introuvable pour le run #{run.id} (gsn checkpoints {run.id}).",
        )
    run.status = "queued"
    run.resume_from = seq
    run.resumes += 1
    run.finished_at = None
    run.error = f"Reprise demandée depuis le checkpoint #{seq}."


def resume_payload(session: Session, run: RunRow) -> dict[str, Any] | None:
    if run.resume_from is None:
        return None
    cp = session.scalars(
        select(RunCheckpointRow).where(
            RunCheckpointRow.run_id == run.id, RunCheckpointRow.seq == run.resume_from
        )
    ).one_or_none()
    if cp is None:
        return None
    return {"seq": cp.seq, "kind": cp.kind, "step": cp.step, "state": cp.state}


def add_events(session: Session, run: RunRow, events: list[dict[str, Any]]) -> int:
    for e in events[:200]:
        session.add(
            RunEventRow(
                run_id=run.id,
                type=str(e.get("type", "log"))[:32],
                level=str(e.get("level", "info"))[:8],
                message=_cut(str(e.get("message", "")), MAX_EVENT_CHARS) or "",
                data=e.get("data") if isinstance(e.get("data"), dict) else None,
            )
        )
    session.flush()
    return min(len(events), 200)


def finish_run(session: Session, run: RunRow, payload: dict[str, Any]) -> None:
    if run.status != "running":
        raise RunError(409, "not_running", f"Le run #{run.id} n'est pas en cours ({run.status}).")
    status = payload.get("status")
    if status not in ("succeeded", "failed"):
        raise RunError(400, "bad_status", "`status` doit valoir `succeeded` ou `failed`.")
    run.status = status
    run.finished_at = _now()
    run.output = _cut(payload.get("output"), MAX_OUTPUT_CHARS)
    run.error = _cut(payload.get("error"), MAX_EVENT_CHARS)
    usage = payload.get("usage") or {}
    run.input_tokens = int(usage.get("inputTokens") or 0)
    run.output_tokens = int(usage.get("outputTokens") or 0)
    run.tool_calls = int(usage.get("toolCalls") or 0)


# --- Jetons d'agents ------------------------------------------------------------------


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def issue_agent_token(session: Session, agent: str) -> str:
    """Nouveau jeton pour l'agent (remplace le précédent). Seule l'empreinte est gardée."""
    secret = secrets.token_urlsafe(32)
    stmt = pg_insert(AgentTokenRow).values(agent=agent, token_hash=_hash(secret))
    session.execute(
        stmt.on_conflict_do_update(
            index_elements=["agent"],
            set_={"token_hash": stmt.excluded.token_hash, "created_at": func.now()},
        )
    )
    return f"{TOKEN_PREFIX}.{agent}.{secret}"


def verify_agent_token(session: Session, token: str) -> str | None:
    """Retourne le nom de l'agent si le jeton est valide."""
    parts = token.split(".", 2)
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        return None
    agent, secret = parts[1], parts[2]
    row = session.get(AgentTokenRow, agent)
    if row is None or not hmac.compare_digest(row.token_hash, _hash(secret)):
        return None
    return agent


def revoke_agent_token(session: Session, agent: str) -> None:
    row = session.get(AgentTokenRow, agent)
    if row is not None:
        session.delete(row)


# --- Planification --------------------------------------------------------------------


def timezone() -> ZoneInfo:
    return ZoneInfo(os.environ.get("GARNISON_TIMEZONE", "Europe/Paris"))


def schedule_due_runs(session: Session, now: datetime | None = None) -> list[RunRow]:
    """Crée les runs planifiés arrivés à échéance.

    - un seul run par échéance (contrainte unique agent + scheduled_for) ;
    - pas de rattrapage en rafale : seule la dernière échéance manquée est créée ;
    - pas de nouveau run si un run de l'agent attend déjà son tour.
    """
    tz = timezone()
    now = (now or _now()).astimezone(tz)
    created: list[RunRow] = []
    agents = session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent"))
    for row in agents:
        expr = row.manifest["spec"]["trigger"].get("schedule")
        if not expr or row.phase == "paused":
            continue
        last = session.scalar(
            select(func.max(RunRow.scheduled_for)).where(RunRow.agent == row.name)
        )
        # Base : la dernière échéance servie, ou l'entrée en vigueur de cette expression si
        # elle est plus récente. Sinon, planifier un agent existant à 8 h, à 15 h,
        # déclencherait aussitôt l'échéance de 8 h « manquée ».
        since = schedule_since(session, row.name, expr)
        base = max(d for d in (last, since, row.created_at) if d is not None).astimezone(tz)
        it = croniter(expr, base)
        due = None
        nxt = it.get_next(datetime)
        while nxt <= now:
            due = nxt
            nxt = it.get_next(datetime)
        if due is None:
            continue
        waiting = session.scalar(
            select(func.count()).where(RunRow.agent == row.name, RunRow.status == "queued")
        )
        if waiting:
            continue
        created.append(create_run(session, row.name, "schedule", scheduled_for=due))
    return created


def schedule_since(session: Session, agent: str, expr: str) -> datetime | None:
    """Depuis quand l'agent porte cette expression cron (révisions consécutives)."""
    from .db import AgentRevisionRow

    sched = AgentRevisionRow.manifest["spec"]["trigger"]["schedule"].astext
    rows = session.execute(
        select(AgentRevisionRow.created_at, sched)
        .where(AgentRevisionRow.agent == agent)
        .order_by(AgentRevisionRow.revision.desc())
        .limit(100)
    )
    since = None
    for created_at, value in rows:
        if value != expr:
            break
        since = created_at
    return since


def next_fire(expr: str, now: datetime | None = None) -> datetime:
    tz = timezone()
    return croniter(expr, (now or _now()).astimezone(tz)).get_next(datetime)
