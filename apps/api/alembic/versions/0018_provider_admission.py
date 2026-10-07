"""Shared provider account concurrency and cooldown state."""

import sqlalchemy as sa
from alembic import op

revision = "0018_provider_admission"
down_revision = "0017_generation_chunk_positions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_slots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("account", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_provider_slots_account", "provider_slots", ["account", "expires_at"])
    op.create_table(
        "provider_cooldowns",
        sa.Column("account", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("provider_slots")
    op.drop_table("provider_cooldowns")
