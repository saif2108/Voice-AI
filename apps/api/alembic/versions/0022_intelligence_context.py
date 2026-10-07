"""Version-pinned intelligence, authoritative caller mapping and redacted context."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0022_intelligence_context"
down_revision = "0021_operation_worker_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_versions", sa.Column("intelligence", pg.JSONB(), nullable=True))
    op.create_table(
        "caller_subjects",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dashboard_actor_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("project_id", "dashboard_actor_id", name="uq_subject_project_actor"),
    )
    op.add_column(
        "sessions",
        sa.Column(
            "subject_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("caller_subjects.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "sessions",
        sa.Column("identity_authority", sa.String(32), server_default="anonymous", nullable=False),
    )
    op.create_table(
        "context_snapshots",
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
        sa.Column(
            "agent_version_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("agent_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("turn_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("manifest", pg.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_context_project_session",
        "context_snapshots",
        ["project_id", "session_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("context_snapshots")
    op.drop_column("sessions", "identity_authority")
    op.drop_column("sessions", "subject_id")
    op.drop_table("caller_subjects")
    op.drop_column("agent_versions", "intelligence")
