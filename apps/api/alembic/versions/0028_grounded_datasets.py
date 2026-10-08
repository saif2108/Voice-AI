"""Grounding manifests and typed dataset records.

Revision ID: 0028_grounded_datasets
Revises: 0027_durable_plans
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0028_grounded_datasets"
down_revision = "0027_durable_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dataset_generations",
        sa.Column(
            "generation_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("document_index_generations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("schema_types", pg.JSONB(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
    )
    op.create_table(
        "dataset_records",
        sa.Column(
            "generation_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("dataset_generations.generation_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("row_number", sa.Integer(), primary_key=True),
        sa.Column("values", pg.JSONB(), nullable=False),
    )
    op.create_table(
        "grounding_manifests",
        sa.Column(
            "request_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("context_snapshots.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("manifest", pg.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def downgrade() -> None:
    op.drop_table("grounding_manifests")
    op.drop_table("dataset_records")
    op.drop_table("dataset_generations")
