"""Passerelle modèles : consommation par appel, coût des runs, pause automatique.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_usage",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("agent", sa.String(63), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_eur", sa.Numeric(14, 6), nullable=False, server_default="0"),
        sa.Column("price_known", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_model_usage_agent_day", "model_usage", ["agent", "day"])
    op.add_column(
        "runs", sa.Column("cost_eur", sa.Numeric(14, 6), nullable=False, server_default="0")
    )
    op.add_column("resources", sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("resources", "paused_until")
    op.drop_column("runs", "cost_eur")
    op.drop_table("model_usage")
