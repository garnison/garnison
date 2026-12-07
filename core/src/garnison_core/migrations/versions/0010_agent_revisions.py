"""Révisions des agents (historique, diff, retour arrière).

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_revisions",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("agent", sa.String(63), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("manifest", JSONB(), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("note", sa.String(200), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("agent", "revision", name="uq_agent_revisions"),
    )
    op.create_index("ix_agent_revisions_agent", "agent_revisions", ["agent"])
    # Les agents existants : leur état actuel devient leur première révision connue.
    op.execute(
        """
        INSERT INTO agent_revisions (agent, revision, manifest, actor, note, created_at)
        SELECT name, generation, manifest, 'system:migration', 'état au passage à l''historique',
               updated_at
        FROM resources WHERE kind = 'Agent'
        """
    )


def downgrade() -> None:
    op.drop_table("agent_revisions")
