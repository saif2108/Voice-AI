"""Durable jobs and immutable document indexing generations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016_background_jobs"
down_revision = "0015_turn_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "background_jobs",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("organization_id", uuid, nullable=False),
        sa.Column(
            "project_id", uuid, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("checkpoint", postgresql.JSONB(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("worker_id", uuid),
        sa.Column("lease_expires_at", timestamp),
        sa.Column("available_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", timestamp),
        sa.Column("finished_at", timestamp),
        sa.Column("error_category", sa.String(64)),
        sa.CheckConstraint(
            "attempt >= 0 AND max_attempts BETWEEN 1 AND 10 AND generation >= 0",
            name="ck_job_attempts",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','failed','cancelled')", name="ck_job_status"
        ),
    )
    op.create_index("ix_background_jobs_project_id", "background_jobs", ["project_id"])
    op.create_index("ix_job_claim", "background_jobs", ["status", "available_at"])
    op.create_table(
        "document_index_generations",
        sa.Column("id", uuid, primary_key=True),
        sa.Column(
            "document_id", uuid, sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("model", sa.String(256), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("error_category", sa.String(64)),
        sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_document_index_generations_document_id", "document_index_generations", ["document_id"]
    )
    op.add_column(
        "documents",
        sa.Column(
            "active_generation_id",
            uuid,
            sa.ForeignKey("document_index_generations.id", ondelete="SET NULL"),
        ),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "generation_id",
            uuid,
            sa.ForeignKey("document_index_generations.id", ondelete="CASCADE"),
        ),
    )
    op.create_index("ix_document_chunks_generation_id", "document_chunks", ["generation_id"])
    op.create_table(
        "agent_version_index_generations",
        sa.Column(
            "agent_version_id",
            uuid,
            sa.ForeignKey("agent_versions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "generation_id",
            uuid,
            sa.ForeignKey("document_index_generations.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )
    op.execute("""
        INSERT INTO document_index_generations
          (id, document_id, status, model, content_hash, chunk_count)
        SELECT gen_random_uuid(), d.id,
          CASE WHEN count(c.id) > 0 AND bool_and(c.embedding IS NOT NULL) THEN 'ready' ELSE 'failed' END,
          'BAAI/bge-small-en-v1.5', encode(sha256(convert_to(d.content, 'UTF8')), 'hex'), count(c.id)
        FROM documents d LEFT JOIN document_chunks c ON c.document_id = d.id GROUP BY d.id
    """)
    op.execute("""UPDATE document_chunks c SET generation_id = g.id
        FROM document_index_generations g WHERE g.document_id = c.document_id""")
    op.execute("""UPDATE documents d SET active_generation_id = g.id
        FROM document_index_generations g WHERE g.document_id = d.id AND g.status = 'ready'""")
    op.execute("""INSERT INTO agent_version_index_generations (agent_version_id, generation_id)
        SELECT a.agent_version_id, d.active_generation_id
        FROM agent_version_knowledge_bases a JOIN agent_versions v ON v.id = a.agent_version_id
        JOIN documents d ON d.knowledge_base_id = a.knowledge_base_id
        WHERE v.status <> 'draft' AND d.active_generation_id IS NOT NULL""")


def downgrade() -> None:
    raise RuntimeError("Generation/job rollback requires an offline reviewed restore")
