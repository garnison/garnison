"""Banc d'essai : une même tâche sur plusieurs modèles.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_runs_trigger", "runs", type_="check")
    op.create_check_constraint(
        "ck_runs_trigger", "runs", "trigger IN ('manual','schedule','api','chat','bench')"
    )
    op.add_column("runs", sa.Column("bench_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_runs_bench_id", "runs", ["bench_id"])
    op.create_table(
        "benches",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("agent", sa.String(63), nullable=False, index=True),
        sa.Column("task", JSONB(), nullable=False),
        sa.Column("models", JSONB(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("benches")
    op.drop_index("ix_runs_bench_id", table_name="runs")
    op.drop_column("runs", "bench_id")
    op.drop_constraint("ck_runs_trigger", "runs", type_="check")
    op.create_check_constraint(
        "ck_runs_trigger", "runs", "trigger IN ('manual','schedule','api','chat')"
    )
