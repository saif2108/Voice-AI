"""Durable scoped memory, revisions, provenance and forgetting tombstones."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0023_durable_memory"
down_revision = "0022_intelligence_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_items",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", UUID(as_uuid=True), nullable=False),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "agent_id",
            UUID(as_uuid=True),
            sa.ForeignKey("agents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "subject_id",
            UUID(as_uuid=True),
            sa.ForeignKey("caller_subjects.id", ondelete="CASCADE"),
        ),
        sa.Column(
            "session_id", UUID(as_uuid=True), sa.ForeignKey("sessions.id", ondelete="CASCADE")
        ),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("scope_id", UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("key", sa.String(128), nullable=False),
        sa.Column("content", sa.Text()),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "project_id", "agent_id", "scope", "scope_id", "key", name="uq_memory_scope_key"
        ),
        sa.CheckConstraint(
            "(scope='subject' AND subject_id IS NOT NULL AND session_id IS NULL AND scope_id=subject_id) OR (scope='session' AND session_id IS NOT NULL AND subject_id IS NULL AND scope_id=session_id)",
            name="ck_memory_scope",
        ),
    )
    op.create_index(
        "ix_memory_recall",
        "memory_items",
        ["project_id", "agent_id", "scope", "scope_id", "status", "expires_at"],
    )
    op.create_table(
        "memory_revisions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "memory_id",
            UUID(as_uuid=True),
            sa.ForeignKey("memory_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text()),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("memory_id", "revision", name="uq_memory_revision"),
    )
    op.create_table(
        "memory_sources",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "revision_id",
            UUID(as_uuid=True),
            sa.ForeignKey("memory_revisions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column(
            "message_id",
            UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.id", ondelete="SET NULL"),
        ),
    )
    op.create_index("ix_memory_sources_revision_id", "memory_sources", ["revision_id"])
    op.create_table(
        "memory_lifecycle_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "memory_id",
            UUID(as_uuid=True),
            sa.ForeignKey("memory_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("actor_id", UUID(as_uuid=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_memory_lifecycle_events_memory_id", "memory_lifecycle_events", ["memory_id"]
    )


def downgrade() -> None:
    for table in ("memory_lifecycle_events", "memory_sources", "memory_revisions", "memory_items"):
        op.drop_table(table)
