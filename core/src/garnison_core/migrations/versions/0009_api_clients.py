"""Invocation des agents par API : clients, webhooks.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-22
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("client", sa.String(63), nullable=True))
    op.add_column("runs", sa.Column("callback_url", sa.Text(), nullable=True))
    op.add_column("runs", sa.Column("webhook_status", sa.String(16), nullable=True))
    op.add_column(
        "runs", sa.Column("webhook_attempts", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("runs", sa.Column("webhook_next_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("webhook_error", sa.Text(), nullable=True))
    op.create_index("ix_runs_client", "runs", ["client"])
    op.create_index(
        "ix_runs_webhook_pending",
        "runs",
        ["webhook_next_at"],
        postgresql_where=sa.text("webhook_status = 'pending'"),
    )
    op.create_table(
        "api_clients",
        sa.Column("name", sa.String(63), primary_key=True),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("webhook_secret", sa.String(64), nullable=False),
        sa.Column("agents", JSONB(), nullable=False),
        sa.Column("webhook_allow", JSONB(), nullable=False),
        sa.Column("rate_per_minute", sa.Integer(), nullable=False),
        sa.Column("quota_per_day", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("api_clients")
    op.drop_index("ix_runs_webhook_pending", table_name="runs")
    op.drop_index("ix_runs_client", table_name="runs")
    for col in ("webhook_error", "webhook_next_at", "webhook_attempts", "webhook_status"):
        op.drop_column("runs", col)
    op.drop_column("runs", "callback_url")
    op.drop_column("runs", "client")
