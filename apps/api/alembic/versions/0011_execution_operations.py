"""Persist bounded execution summaries for project diagnostics."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_execution_operations"
down_revision = "0010_session_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "execution_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("span_id", sa.String(32), nullable=False),
        sa.Column("parent_span_id", sa.String(32)),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("deployment_id", postgresql.UUID(as_uuid=True)),
        sa.Column("turn_id", postgresql.UUID(as_uuid=True)),
        sa.Column("workflow_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("workflow_node_id", sa.String(128)),
        sa.Column("provider_call_id", sa.String(64)),
        sa.Column("tool_call_id", sa.String(128)),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(128)),
        sa.Column("attributes", postgresql.JSONB(), nullable=False),
    )
    for column in ("trace_id", "project_id", "session_id", "turn_id"):
        op.create_index(f"ix_execution_operations_{column}", "execution_operations", [column])


def downgrade() -> None:
    op.drop_table("execution_operations")
