"""Remplacement de modèle : par agent, par conversation, par run.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("resources", "chat_sessions", "runs"):
        op.add_column(table, sa.Column("model_override", JSONB(), nullable=True))


def downgrade() -> None:
    for table in ("resources", "chat_sessions", "runs"):
        op.drop_column(table, "model_override")
