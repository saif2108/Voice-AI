"""Explicit required knowledge policy without changing legacy hashes."""

import sqlalchemy as sa
from alembic import op

revision = "0019_required_knowledge"
down_revision = "0018_provider_admission"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_versions",
        sa.Column("require_knowledge", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("agent_versions", "require_knowledge")
