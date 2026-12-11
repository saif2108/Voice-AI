"""Durable aggregate execution budgets and invocation intents.

Revision ID: 0025_execution_controls
Revises: 0024_memory_extraction
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025_execution_controls"
down_revision = "0024_memory_extraction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "execution_budgets",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("organization_id", uuid, nullable=False),
        sa.Column(
            "project_id", uuid, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "session_id", uuid, sa.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "agent_version_id",
            uuid,
            sa.ForeignKey("agent_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("policy", postgresql.JSONB(), nullable=False),
        sa.Column("consumed", postgresql.JSONB(), nullable=False),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "execution_reservations",
        sa.Column("id", uuid, primary_key=True),
        sa.Column(
            "execution_id",
            uuid,
            sa.ForeignKey("execution_budgets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("reserved", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
    )
    op.create_index(
        "ix_execution_reservations_execution_id", "execution_reservations", ["execution_id"]
    )
    op.create_table(
        "tool_invocations",
        sa.Column(
            "execution_id",
            uuid,
            sa.ForeignKey("execution_budgets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("invocation_id", sa.String(128), primary_key=True),
        sa.Column("step_id", sa.String(128)),
        sa.Column("tool_name", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("owner_generation", sa.Integer()),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("side_effect", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("result_metadata", postgresql.JSONB(), nullable=False),
        sa.Column("error_category", sa.String(64)),
    )


def downgrade() -> None:
    op.drop_table("tool_invocations")
    op.drop_table("execution_reservations")
    op.drop_table("execution_budgets")
