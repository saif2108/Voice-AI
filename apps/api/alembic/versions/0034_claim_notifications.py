"""Additive claim infrastructure; no backfill or development migration."""

from alembic import op

revision = "0034_claim_notifications"
down_revision = "0033_claim_events_access"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE claim_notification_commands (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	grant_id UUID NOT NULL,
	actor_id UUID NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	action VARCHAR(16) NOT NULL,
	reason VARCHAR(200) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (project_id, request_key),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id),
	FOREIGN KEY(grant_id) REFERENCES claim_access_grants (id),
	FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT
)""")
    op.execute("""CREATE TABLE claim_notification_requests (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	grant_id UUID NOT NULL,
	generation INTEGER NOT NULL,
	actor_id UUID NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	destination VARCHAR(16) NOT NULL,
	channel VARCHAR(16) NOT NULL,
	reason VARCHAR(200) NOT NULL,
	consent_reference VARCHAR(128) NOT NULL,
	state VARCHAR(16) NOT NULL,
	ciphertext VARCHAR(2048),
	key_id VARCHAR(64) NOT NULL,
	reserve_microunits INTEGER NOT NULL,
	error_code VARCHAR(64),
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(grant_id, claim_id, project_id, generation) REFERENCES claim_access_grants (id, claim_id, project_id, generation),
	UNIQUE (project_id, request_key),
	UNIQUE (id, project_id, claim_id),
	CHECK (channel IN ('sms','whatsapp')),
	CHECK (state IN ('queued','accepted','sent','delivered','read','failed','uncertain','cancelled')),
	CHECK (generation > 0 AND reserve_microunits > 0),
	FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT
)""")
    op.execute(
        """CREATE INDEX ix_claim_notification_requests_created_at ON claim_notification_requests (created_at)"""
    )
    op.execute("""CREATE TABLE claim_notification_attempts (
	id UUID NOT NULL,
	notification_id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	number INTEGER NOT NULL,
	state VARCHAR(16) NOT NULL,
	provider_account VARCHAR(128) NOT NULL,
	provider_id VARCHAR(128),
	error_code VARCHAR(64),
	intent_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CHECK (state IN ('intent','retry_rejected','accepted','sent','delivered','read','failed','uncertain')),
	UNIQUE (notification_id, number),
	UNIQUE (provider_account, provider_id),
	CHECK (number BETWEEN 1 AND 3),
	FOREIGN KEY(notification_id, project_id, claim_id) REFERENCES claim_notification_requests (id, project_id, claim_id)
)""")
    op.execute("""CREATE TABLE claim_notification_events (
	id VARCHAR(64) NOT NULL,
	attempt_id UUID NOT NULL,
	state VARCHAR(16) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(attempt_id) REFERENCES claim_notification_attempts (id)
)""")


def downgrade() -> None:
    op.drop_table("claim_notification_events")
    op.drop_table("claim_notification_attempts")
    op.drop_table("claim_notification_requests")
    op.drop_table("claim_notification_commands")
