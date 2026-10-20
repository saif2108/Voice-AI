"""Private evidence and immutable confirmed exports; no backfill."""
from alembic import op

revision = "0035_claim_review_evidence"
down_revision = "0034_claim_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE claim_evidence (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	requirement_id VARCHAR(64) NOT NULL,
	replaces_id UUID,
	filename VARCHAR(120) NOT NULL,
	media_type VARCHAR(64) NOT NULL,
	size INTEGER NOT NULL,
	content_hash VARCHAR(64) NOT NULL,
	content BYTEA NOT NULL,
	revision INTEGER NOT NULL,
	scan_status VARCHAR(16) NOT NULL,
	review_status VARCHAR(16) NOT NULL,
	rejection_code VARCHAR(32),
	uploaded_by VARCHAR(80) NOT NULL,
	reviewed_by VARCHAR(80),
	reviewed_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id),
	UNIQUE (id, claim_id, project_id),
	FOREIGN KEY(replaces_id, claim_id, project_id) REFERENCES claim_evidence (id, claim_id, project_id),
	CHECK (size > 0 AND size <= 5242880 AND revision > 0),
	CHECK (scan_status IN ('pending','clean','infected','unavailable')),
	CHECK (review_status IN ('pending','accepted','rejected','superseded'))
)""")
    op.execute("""CREATE TABLE claim_final_snapshots (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	claim_revision INTEGER NOT NULL,
	form_revision INTEGER NOT NULL,
	schema_id UUID NOT NULL,
	schema_version INTEGER NOT NULL,
	customer_session_id UUID NOT NULL,
	snapshot JSONB NOT NULL,
	digest VARCHAR(64) NOT NULL,
	confirmed_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id),
	UNIQUE (id, claim_id, project_id),
	UNIQUE (claim_id, claim_revision, form_revision),
	FOREIGN KEY(claim_id, schema_id, project_id) REFERENCES claim_requests (id, schema_id, project_id),
	FOREIGN KEY(customer_session_id, claim_id, project_id) REFERENCES claim_customer_sessions (id, claim_id, project_id),
	CHECK (claim_revision > 0 AND form_revision > 0 AND schema_version > 0)
)""")
    op.execute("""CREATE TABLE claim_exports (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	snapshot_id UUID NOT NULL,
	status VARCHAR(16) NOT NULL,
	content BYTEA,
	content_hash VARCHAR(64),
	error_code VARCHAR(64),
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	completed_at TIMESTAMP WITH TIME ZONE,
	PRIMARY KEY (id),
	FOREIGN KEY(snapshot_id, claim_id, project_id) REFERENCES claim_final_snapshots (id, claim_id, project_id),
	UNIQUE (snapshot_id),
	CHECK (status IN ('queued','generating','ready','failed'))
)""")
    op.execute("""CREATE TABLE claim_review_operations (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	principal VARCHAR(80) NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	result JSONB NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id),
	UNIQUE (project_id, principal, request_key)
)""")
    op.execute("CREATE UNIQUE INDEX uq_claim_evidence_active ON claim_evidence (claim_id, requirement_id) WHERE review_status != 'superseded'")

    op.execute('CREATE INDEX ix_claim_evidence_scope ON claim_evidence (project_id, claim_id, created_at)')
    op.execute('CREATE INDEX ix_claim_exports_scope ON claim_exports (project_id, claim_id, created_at)')
    op.execute('CREATE INDEX ix_claim_review_history ON claim_review_operations (project_id, claim_id, created_at)')


def downgrade() -> None:
    op.drop_table('claim_review_operations')
    op.drop_table('claim_exports')
    op.drop_table('claim_final_snapshots')
    op.drop_table('claim_evidence')
