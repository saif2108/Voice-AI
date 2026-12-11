"""Published-version deployments and PostgreSQL worker leases."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012_deployments_workers"
down_revision = "0011_execution_operations"
branch_labels = None
depends_on = None

U = postgresql.UUID(as_uuid=True)
T = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "deployments",
        sa.Column("id", U, primary_key=True),
        sa.Column("organization_id", U, nullable=False),
        sa.Column("project_id", U, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", U, sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("agent_version_id", U, sa.ForeignKey("agent_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("environment", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_by", U, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", T, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("project_id", "agent_id", "environment", name="uq_deployments_target"),
    )
    op.create_index("ix_deployments_project_id", "deployments", ["project_id"])
    op.create_table(
        "deployment_revisions",
        sa.Column("id", U, primary_key=True),
        sa.Column("deployment_id", U, sa.ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", U, nullable=False),
        sa.Column("agent_version_id", U, sa.ForeignKey("agent_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("deployment_id", "revision", name="uq_deployment_revisions_n"),
    )
    op.create_index("ix_deployment_revisions_deployment_id", "deployment_revisions", ["deployment_id"])
    op.create_index("ix_deployment_revisions_project_id", "deployment_revisions", ["project_id"])
    op.create_table(
        "runtime_workers",
        sa.Column("id", U, primary_key=True),
        sa.Column("organization_id", U, nullable=False),
        sa.Column("project_id", U, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("identity", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("heartbeat_at", T, nullable=False),
        sa.Column("lease_expires_at", T, nullable=False),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_runtime_workers_project_id", "runtime_workers", ["project_id"])
    op.create_table(
        "worker_assignments",
        sa.Column("session_id", U, sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("worker_id", U, sa.ForeignKey("runtime_workers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", U, nullable=False),
        sa.Column("lease_expires_at", T, nullable=False),
        sa.Column("assigned_at", T, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_worker_assignments_worker_id", "worker_assignments", ["worker_id"])
    op.create_index("ix_worker_assignments_project_id", "worker_assignments", ["project_id"])
    op.create_foreign_key(
        "fk_sessions_deployment", "sessions", "deployments", ["deployment_id"], ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint("fk_sessions_deployment", "sessions", type_="foreignkey")
    op.drop_table("worker_assignments")
    op.drop_table("runtime_workers")
    op.drop_table("deployment_revisions")
    op.drop_table("deployments")
