"""Preserve verified grounding references across workflow recovery."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0029_workflow_grounding"
down_revision = "0028_grounded_datasets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_runs",
        sa.Column("grounding_sources", pg.JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("workflow_runs", "grounding_sources")
