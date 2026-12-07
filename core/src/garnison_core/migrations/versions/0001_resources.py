"""Table resources : état voulu des Agent, Tool, Secret et Policy.

Revision ID: 0001
Revises:
Create Date: 2026-11-21
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resources",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("name", sa.String(63), nullable=False),
        sa.Column("manifest", JSONB(), nullable=False),
        sa.Column("labels", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("phase", sa.String(16), nullable=True),
        sa.Column("phase_reason", sa.Text(), nullable=True),
        sa.Column("phase_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("kind", "name", name="uq_resources_kind_name"),
        sa.CheckConstraint(
            "phase IS NULL OR phase IN ('pending','running','paused','completed','failed')",
            name="ck_resources_phase",
        ),
    )
    op.create_index("ix_resources_kind", "resources", ["kind"])
    op.create_index("ix_resources_labels", "resources", ["labels"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_table("resources")
