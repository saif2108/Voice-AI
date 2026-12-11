"""Durable turn admission and fencing generation retention."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015_turn_receipts"
down_revision = "0014_worker_fencing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "turn_receipts",
        sa.Column("id", uuid, primary_key=True),
        sa.Column(
            "session_id", uuid, sa.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("project_id", uuid, nullable=False),
        sa.Column("organization_id", uuid, nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(64)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("response", sa.Text()),
        sa.Column("error_category", sa.String(64)),
        sa.Column("lease_expires_at", timestamp, nullable=False),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("session_id", "request_key", name="uq_turn_request"),
        sa.CheckConstraint(
            "status IN ('accepted','running','completed','failed','cancelled','uncertain')",
            name="ck_turn_status",
        ),
    )
    op.create_index("ix_turn_receipts_project_id", "turn_receipts", ["project_id"])
    op.create_index(
        "uq_active_session_turn",
        "turn_receipts",
        ["session_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('accepted','running')"),
    )
    op.drop_constraint(
        "worker_assignments_worker_id_fkey", "worker_assignments", type_="foreignkey"
    )
    op.alter_column("worker_assignments", "worker_id", nullable=True)
    op.create_foreign_key(
        "worker_assignments_worker_id_fkey",
        "worker_assignments",
        "runtime_workers",
        ["worker_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_process_project", "runtime_workers", ["process_id", "project_id"]
    )


def downgrade() -> None:
    raise RuntimeError("Turn receipt rollback requires an offline reviewed recovery procedure")
