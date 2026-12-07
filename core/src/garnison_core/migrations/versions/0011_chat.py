"""Chat avec un agent : sessions, runs de type chat.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_runs_trigger", "runs", type_="check")
    op.create_check_constraint(
        "ck_runs_trigger", "runs", "trigger IN ('manual','schedule','api','chat')"
    )
    op.add_column("runs", sa.Column("session_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_runs_session_id", "runs", ["session_id"])
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("agent", sa.String(63), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("family", sa.String(16), nullable=True),
        sa.Column("messages", JSONB(), nullable=False, server_default="[]"),
        sa.Column("turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_eur", sa.Numeric(14, 6), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_chat_sessions_agent", "chat_sessions", ["agent"])


def downgrade() -> None:
    op.drop_table("chat_sessions")
    op.drop_index("ix_runs_session_id", table_name="runs")
    op.drop_column("runs", "session_id")
    op.drop_constraint("ck_runs_trigger", "runs", type_="check")
    op.create_check_constraint("ck_runs_trigger", "runs", "trigger IN ('manual','schedule','api')")
