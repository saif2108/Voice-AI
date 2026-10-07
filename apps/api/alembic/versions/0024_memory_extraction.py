"""Fence durable extraction against corrections and forgetting.

Revision ID: 0024_memory_extraction
Revises: 0023_durable_memory
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0024_memory_extraction"
down_revision = "0023_durable_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_scope_generations",
        sa.Column(
            "agent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("scope", sa.String(16), primary_key=True),
        sa.Column("scope_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("memory_scope_generations")
