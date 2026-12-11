"""Durable scoped user response feedback."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0030_response_feedback"
down_revision = "0029_workflow_grounding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "response_feedback",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("agent_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_version_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "message_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("turn_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "actor_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rating", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("message_id", "actor_id", name="uq_feedback_actor_message"),
    )
    op.create_index("ix_response_feedback_project_id", "response_feedback", ["project_id"])
    op.create_index("ix_response_feedback_session_id", "response_feedback", ["session_id"])


def downgrade() -> None:
    op.drop_table("response_feedback")
