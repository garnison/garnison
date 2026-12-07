"""Schéma PostgreSQL : une table `resources` pour l'état voulu de chaque ressource."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, get_args

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

Phase = Literal["pending", "running", "paused", "completed", "failed"]
PHASES: tuple[str, ...] = get_args(Phase)


class Base(DeclarativeBase):
    pass


class ResourceRow(Base):
    __tablename__ = "resources"
    __table_args__ = (
        UniqueConstraint("kind", "name", name="uq_resources_kind_name"),
        CheckConstraint(
            "phase IS NULL OR phase IN ('pending','running','paused','completed','failed')",
            name="ck_resources_phase",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(63))
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB)
    labels: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)
    generation: Mapped[int] = mapped_column(Integer, default=1)
    # Statut : uniquement pour les agents.
    phase: Mapped[str | None] = mapped_column(String(16), nullable=True)
    phase_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    phase_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Pause automatique (budget) : reprise prévue à cette date.
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Modèle de remplacement (gsn set model) : {provider, name, secretRef?, baseUrl?}, sans
    # redéployer l'agent. Hors manifeste : un apply ne l'efface pas.
    model_override: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


def make_engine(url: str) -> Engine:
    return create_engine(url, pool_pre_ping=True)


def make_sessionmaker(engine: Engine) -> sessionmaker:
    return sessionmaker(engine, expire_on_commit=False)


# --- Exécutions (Runs) -------------------------------------------------------------

RunTrigger = Literal["manual", "schedule", "api"]
RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
RUN_STATUSES: tuple[str, ...] = get_args(RunStatus)
RUN_FINAL = ("succeeded", "failed", "cancelled")


class RunRow(Base):
    __tablename__ = "runs"
    __table_args__ = (
        UniqueConstraint("agent", "scheduled_for", name="uq_runs_agent_scheduled_for"),
        CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled')", name="ck_runs_status"
        ),
        CheckConstraint(
            "trigger IN ('manual','schedule','api','chat','bench')", name="ck_runs_trigger"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    generation: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    input: Mapped[str | None] = mapped_column(Text, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resumes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    resume_from: Mapped[int | None] = mapped_column(Integer, nullable=True)  # n° de checkpoint
    # Chat (étape 26) : le run est un tour de cette conversation
    session_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    # Modèle imposé à ce run (conversation, banc d'essai) : prioritaire sur celui de l'agent.
    model_override: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    bench_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    # Invocation par API (étape 15)
    client: Mapped[str | None] = mapped_column(String(63), nullable=True, index=True)
    callback_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    webhook_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    webhook_next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    webhook_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class RunEventRow(Base):
    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    type: Mapped[str] = mapped_column(String(32))
    level: Mapped[str] = mapped_column(String(8), default="info")
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class AgentTokenRow(Base):
    """Empreinte du jeton d'un agent (le jeton lui-même n'est jamais stocké)."""

    __tablename__ = "agent_tokens"

    agent: Mapped[str] = mapped_column(String(63), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ModelUsageRow(Base):
    """Un appel à un modèle passé par la passerelle, avec son coût estimé."""

    __tablename__ = "model_usage"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    day: Mapped[date] = mapped_column(Date, index=True)  # jour local (GARNISON_TIMEZONE)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(128))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    price_known: Mapped[bool] = mapped_column(Boolean, default=True)


class ToolCallRow(Base):
    """Un appel d'outil vu par la passerelle MCP (accepté ou refusé), relevé dans son journal."""

    __tablename__ = "tool_calls"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    tool: Mapped[str] = mapped_column(String(63))
    action: Mapped[str] = mapped_column(String(128))
    allowed: Mapped[bool] = mapped_column(Boolean)
    http_status: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SecretValueRow(Base):
    """Valeur chiffrée d'un Secret à source `store` (AES-256-GCM, AAD = nom)."""

    __tablename__ = "secret_values"

    name: Mapped[str] = mapped_column(String(63), primary_key=True)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_id: Mapped[str] = mapped_column(String(16))
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEventRow(Base):
    """Journal d'audit en ajout seul, chaîné par SHA-256 (voir audit.py)."""

    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    actor: Mapped[str] = mapped_column(String(64))  # admin | agent:<nom> | system:<composant>
    agent: Mapped[str | None] = mapped_column(String(63), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    target: Mapped[str | None] = mapped_column(String(200), nullable=True)
    action: Mapped[str | None] = mapped_column(String(128), nullable=True)
    result: Mapped[str] = mapped_column(String(16))  # ok | denied | failed
    cost_eur: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class RunCheckpointRow(Base):
    """État sauvegardé d'un run : conversation avec le modèle et compteurs (voir runtime)."""

    __tablename__ = "run_checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_run_checkpoints_run_seq"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(16))  # step | tool_call
    step: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ApprovalRow(Base):
    """Demande d'approbation d'une action sensible (approval.required_for).

    Une par appel d'outil (run_id, call_id) : après une reprise, le même appel retrouve sa
    demande, et une action approuvée n'est exécutée qu'une fois.
    """

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("run_id", "call_id", name="uq_approvals_run_call"),
        CheckConstraint(
            "status IN ('pending','approved','denied','expired','executed','failed')",
            name="ck_approvals_status",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("runs.id", ondelete="CASCADE"), index=True
    )
    call_id: Mapped[str] = mapped_column(String(128))
    agent: Mapped[str] = mapped_column(String(63), index=True)
    tool: Mapped[str] = mapped_column(String(63))
    action: Mapped[str] = mapped_column(String(128))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_error: Mapped[bool] = mapped_column(Boolean, default=False)


class ApiClientRow(Base):
    """Client autorisé à invoquer des agents par API (clé `gsk.<client>.<secret>`)."""

    __tablename__ = "api_clients"

    name: Mapped[str] = mapped_column(String(63), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    webhook_secret: Mapped[str] = mapped_column(String(64))  # signature HMAC des webhooks
    agents: Mapped[list[str]] = mapped_column(JSONB)  # ["*"] = tous
    webhook_allow: Mapped[list[str]] = mapped_column(JSONB)  # préfixes d'URL autorisés
    rate_per_minute: Mapped[int] = mapped_column(Integer)
    quota_per_day: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentRevisionRow(Base):
    """Révision d'un agent : le manifeste complet à chaque apply qui le crée ou le modifie.

    Le numéro de révision est la génération. L'historique survit à la suppression de l'agent
    (une recréation reprend la numérotation après la dernière révision)."""

    __tablename__ = "agent_revisions"
    __table_args__ = (UniqueConstraint("agent", "revision", name="uq_agent_revisions"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor: Mapped[str] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatSessionRow(Base):
    """Conversation avec un agent. Chaque message est un run (trigger « chat ») exécuté dans le
    conteneur de l'agent, sous ses règles ; `messages` garde l'historique au format du
    fournisseur, renvoyé par le worker à la fin de chaque tour."""

    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    family: Mapped[str | None] = mapped_column(String(16), nullable=True)  # anthropic | openai
    messages: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    turns: Mapped[int] = mapped_column(Integer, default=0)
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    # Modèle choisi dans le chat, effectif au tour suivant.
    model_override: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShareLinkRow(Base):
    """Lien de partage d'un replay (lecture seule, expurgé). Seule l'empreinte du jeton est
    gardée ; un lien expire ou se révoque."""

    __tablename__ = "share_links"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # session | run
    target: Mapped[int] = mapped_column(BigInteger)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    views: Mapped[int] = mapped_column(Integer, default=0)


class BenchRow(Base):
    """Banc d'essai : la même tâche lancée sur plusieurs modèles (un run par modèle)."""

    __tablename__ = "benches"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    agent: Mapped[str] = mapped_column(String(63), index=True)
    task: Mapped[dict[str, Any]] = mapped_column(JSONB)
    models: Mapped[list[Any]] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
