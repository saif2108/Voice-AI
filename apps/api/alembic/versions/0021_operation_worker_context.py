"""Correlate durable operations with actual worker and assignment epoch."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0021_operation_worker_context"
down_revision = "0020_auth_admission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("execution_operations", sa.Column("process_id", postgresql.UUID(as_uuid=True)))
    op.add_column("execution_operations", sa.Column("worker_id", postgresql.UUID(as_uuid=True)))
    op.add_column("execution_operations", sa.Column("assignment_generation", sa.Integer()))


def downgrade() -> None:
    op.drop_column("execution_operations", "assignment_generation")
    op.drop_column("execution_operations", "worker_id")
    op.drop_column("execution_operations", "process_id")
