"""Allow retained chunks from multiple immutable generations."""

from alembic import op

revision = "0017_generation_chunk_positions"
down_revision = "0016_background_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_document_chunks_document_index", "document_chunks", type_="unique")
    op.create_unique_constraint(
        "uq_generation_chunk_position", "document_chunks", ["generation_id", "chunk_index"]
    )


def downgrade() -> None:
    raise RuntimeError("Generation rollback requires reviewed offline data reconciliation")
