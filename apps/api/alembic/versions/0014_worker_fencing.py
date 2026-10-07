"""Stable process identity and monotonic session assignment generations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_worker_fencing"
down_revision = "0013_evaluations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_processes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("identity", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("capacity > 0", name="ck_worker_process_capacity"),
    )
    op.add_column("runtime_workers", sa.Column("process_id", postgresql.UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_worker_process",
        "runtime_workers",
        "worker_processes",
        ["process_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_runtime_workers_process_id", "runtime_workers", ["process_id"])
    op.add_column(
        "worker_assignments",
        sa.Column("generation", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_check_constraint("ck_assignment_generation", "worker_assignments", "generation > 0")


def downgrade() -> None:
    raise RuntimeError("Worker fencing downgrade requires a coordinated offline rollback")
