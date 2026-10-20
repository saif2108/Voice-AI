"""Additive claim infrastructure; no backfill or development migration."""

from alembic import op

revision = "0033_claim_events_access"
down_revision = "0032_claim_telephony"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE claim_access_grants (
	id UUID NOT NULL,
	replaces_grant_id UUID,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	generation INTEGER NOT NULL,
	token_hash VARCHAR(64) NOT NULL,
	issued_by UUID NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	consumed_at TIMESTAMP WITH TIME ZONE,
	revoked_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
	UNIQUE (id, claim_id, project_id, generation),
	CHECK (generation >= 1),
	UNIQUE (replaces_grant_id),
	FOREIGN KEY(replaces_grant_id) REFERENCES claim_access_grants (id),
	UNIQUE (token_hash),
	FOREIGN KEY(issued_by) REFERENCES users (id) ON DELETE RESTRICT
)""")
    op.execute(
        """CREATE INDEX ix_claim_access_grants_expires_at ON claim_access_grants (expires_at)"""
    )
    op.execute("""CREATE TABLE claim_access_rates (
	bucket VARCHAR(64) NOT NULL,
	"window" TIMESTAMP WITH TIME ZONE NOT NULL,
	count INTEGER NOT NULL,
	PRIMARY KEY (bucket)
)""")
    op.execute("""CREATE TABLE claim_event_streams (
	claim_id UUID NOT NULL,
	project_id UUID NOT NULL,
	sequence INTEGER NOT NULL,
	PRIMARY KEY (claim_id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
	CHECK (sequence >= 0)
)""")
    op.execute("""CREATE TABLE claim_events (
	id UUID NOT NULL,
	claim_id UUID NOT NULL,
	project_id UUID NOT NULL,
	sequence INTEGER NOT NULL,
	payload JSONB NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
	UNIQUE (claim_id, sequence),
	CHECK (sequence > 0)
)""")
    op.execute("""CREATE INDEX ix_claim_events_created_at ON claim_events (created_at)""")
    op.execute("""CREATE TABLE claim_stream_connections (
	id UUID NOT NULL,
	principal VARCHAR(128) NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id)
)""")
    op.execute(
        """CREATE INDEX ix_claim_stream_connections_principal ON claim_stream_connections (principal)"""
    )
    op.execute(
        """CREATE INDEX ix_claim_stream_connections_expires_at ON claim_stream_connections (expires_at)"""
    )
    op.execute("""CREATE TABLE claim_customer_sessions (
	id UUID NOT NULL,
	grant_id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	generation INTEGER NOT NULL,
	secret_hash VARCHAR(64) NOT NULL,
	csrf_hash VARCHAR(64) NOT NULL,
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
	revoked_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	UNIQUE (id, claim_id, project_id),
	FOREIGN KEY(grant_id, claim_id, project_id, generation) REFERENCES claim_access_grants (id, claim_id, project_id, generation) ON DELETE CASCADE,
	UNIQUE (secret_hash)
)""")
    op.execute(
        """CREATE INDEX ix_claim_customer_sessions_expires_at ON claim_customer_sessions (expires_at)"""
    )
    op.execute("""CREATE TABLE claim_customer_attestations (
	id UUID NOT NULL,
	claim_id UUID NOT NULL,
	project_id UUID NOT NULL,
	customer_session_id UUID NOT NULL,
	field_id VARCHAR(64) NOT NULL,
	value_hash VARCHAR(64) NOT NULL,
	claim_revision INTEGER NOT NULL,
	form_revision INTEGER NOT NULL,
	field_revision INTEGER NOT NULL,
	text_version VARCHAR(32) NOT NULL,
	invalidated_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(customer_session_id, claim_id, project_id) REFERENCES claim_customer_sessions (id, claim_id, project_id),
	CHECK (claim_revision > 0 AND form_revision > 0 AND field_revision > 0),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
	FOREIGN KEY(customer_session_id) REFERENCES claim_customer_sessions (id)
)""")
    op.execute("""CREATE TABLE claim_customer_operations (
	id UUID NOT NULL,
	claim_id UUID NOT NULL,
	project_id UUID NOT NULL,
	customer_session_id UUID NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	result JSONB NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(customer_session_id, claim_id, project_id) REFERENCES claim_customer_sessions (id, claim_id, project_id),
	UNIQUE (customer_session_id, request_key),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id) ON DELETE CASCADE,
	FOREIGN KEY(customer_session_id) REFERENCES claim_customer_sessions (id)
)""")


def downgrade() -> None:
    op.drop_table("claim_customer_operations")
    op.drop_table("claim_customer_attestations")
    op.drop_table("claim_customer_sessions")
    op.drop_table("claim_stream_connections")
    op.drop_table("claim_events")
    op.drop_table("claim_event_streams")
    op.drop_table("claim_access_rates")
    op.drop_table("claim_access_grants")
