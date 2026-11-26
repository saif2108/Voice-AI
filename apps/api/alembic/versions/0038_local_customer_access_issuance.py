"""Receipt-only idempotency for local customer access issuance."""

from alembic import op

revision = "0038_local_access"
down_revision = "0037_claim_handoffs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE claim_local_access_issuances (
            id UUID PRIMARY KEY,
            project_id UUID NOT NULL,
            claim_id UUID NOT NULL,
            actor_id UUID NOT NULL,
            grant_id UUID NOT NULL,
            generation INTEGER NOT NULL,
            request_key VARCHAR(128) NOT NULL,
            input_hash VARCHAR(64) NOT NULL,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
            CONSTRAINT fk_local_access_issuance_claim_scope
                FOREIGN KEY (claim_id, project_id)
                REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
            CONSTRAINT fk_local_access_issuance_grant_scope
                FOREIGN KEY (grant_id, claim_id, project_id, generation)
                REFERENCES claim_access_grants (id, claim_id, project_id, generation)
                ON DELETE CASCADE,
            CONSTRAINT fk_local_access_issuance_actor
                FOREIGN KEY (actor_id) REFERENCES users (id) ON DELETE RESTRICT,
            CONSTRAINT uq_local_access_issuance_key UNIQUE (project_id, request_key),
            CONSTRAINT uq_local_access_issuance_grant UNIQUE (grant_id),
            CONSTRAINT ck_local_access_issuance_generation CHECK (generation > 0),
            CONSTRAINT ck_local_access_issuance_key CHECK (request_key ~ '^[!-~]{1,128}$'),
            CONSTRAINT ck_local_access_issuance_hash CHECK (input_hash ~ '^[0-9a-f]{64}$')
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_local_access_issuance_claim_created "
        "ON claim_local_access_issuances (project_id, claim_id, created_at)"
    )


def downgrade() -> None:
    op.drop_table("claim_local_access_issuances")
