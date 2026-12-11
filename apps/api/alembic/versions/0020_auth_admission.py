"""Shared authentication request admission."""

import sqlalchemy as sa
from alembic import op

revision = "0020_auth_admission"
down_revision = "0019_required_knowledge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_rate_buckets",
        sa.Column("bucket", sa.String(64), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("auth_rate_buckets")
