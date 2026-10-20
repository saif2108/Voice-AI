"""Add durable claim outbound calls; no data backfill."""

from alembic import op

revision = "0032_claim_telephony"
down_revision = "0031_claim_domain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_version_call_scope", "agent_versions", ["id", "project_id"])
    op.create_unique_constraint(
        "uq_runtime_call_scope", "sessions", ["id", "project_id", "agent_version_id"]
    )
    op.create_unique_constraint(
        "uq_claim_attempt_call_scope",
        "claim_sessions",
        ["id", "project_id", "claim_id", "runtime_session_id"],
    )
    op.execute("""CREATE TABLE claim_call_requests (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	agent_version_id UUID NOT NULL,
	actor_id UUID NOT NULL,
	destination VARCHAR(16) NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	consent_reference VARCHAR(128) NOT NULL,
	reason VARCHAR(200) NOT NULL,
	state VARCHAR(16) NOT NULL,
	revision INTEGER NOT NULL,
	generation INTEGER NOT NULL,
	attempt_count INTEGER NOT NULL,
	retry_enabled BOOLEAN NOT NULL,
	cancel_requested BOOLEAN NOT NULL,
	cancelled_by UUID,
	cancellation_reason VARCHAR(200),
	failure_code VARCHAR(64),
	scheduled_at TIMESTAMP WITH TIME ZONE NOT NULL,
	timezone VARCHAR(64) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(claim_id, project_id) REFERENCES claim_requests (id, project_id),
	FOREIGN KEY(agent_version_id, project_id) REFERENCES agent_versions (id, project_id),
	CONSTRAINT uq_call_request_key UNIQUE (project_id, request_key),
	CONSTRAINT uq_call_scope UNIQUE (id, project_id, claim_id, agent_version_id),
	CHECK (revision >= 1 AND generation >= 1 AND attempt_count BETWEEN 0 AND 2),
	CHECK (state IN ('queued','scheduled','preparing','ready','initiating','dialing','connected','ending','completed','busy','no_answer','failed','cancelled','uncertain')),
	FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT,
	FOREIGN KEY(cancelled_by) REFERENCES users (id) ON DELETE RESTRICT
)""")
    op.execute("CREATE INDEX ix_call_due ON claim_call_requests (state, scheduled_at)")
    op.execute(
        "CREATE UNIQUE INDEX uq_call_active_claim ON claim_call_requests (claim_id) WHERE state NOT IN ('completed','busy','no_answer','failed','cancelled')"
    )
    op.execute("""CREATE TABLE claim_call_attempts (
	id UUID NOT NULL,
	request_id UUID NOT NULL,
	project_id UUID NOT NULL,
	claim_id UUID NOT NULL,
	agent_version_id UUID NOT NULL,
	claim_session_id UUID NOT NULL,
	runtime_session_id UUID NOT NULL,
	number INTEGER NOT NULL,
	room VARCHAR(128) NOT NULL,
	participant VARCHAR(128) NOT NULL,
	state VARCHAR(16) NOT NULL,
	worker_id UUID,
	worker_generation INTEGER,
	participant_sid VARCHAR(128),
	provider_call_id VARCHAR(256),
	provider_full_id VARCHAR(256),
	carrier_call_id VARCHAR(128),
	failure_code VARCHAR(64),
	reserve_microunits INTEGER NOT NULL,
	dispatch_intent_at TIMESTAMP WITH TIME ZONE,
	connected_at TIMESTAMP WITH TIME ZONE,
	ended_at TIMESTAMP WITH TIME ZONE,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(request_id, project_id, claim_id, agent_version_id) REFERENCES claim_call_requests (id, project_id, claim_id, agent_version_id),
	FOREIGN KEY(runtime_session_id, project_id, agent_version_id) REFERENCES sessions (id, project_id, agent_version_id),
	FOREIGN KEY(claim_session_id, project_id, claim_id, runtime_session_id) REFERENCES claim_sessions (id, project_id, claim_id, runtime_session_id),
	CONSTRAINT uq_call_attempt_number UNIQUE (request_id, number),
	CHECK (number BETWEEN 1 AND 2 AND reserve_microunits > 0),
	CHECK (state IN ('queued','scheduled','preparing','ready','initiating','dialing','connected','ending','completed','busy','no_answer','failed','cancelled','uncertain')),
	UNIQUE (claim_session_id),
	UNIQUE (runtime_session_id),
	UNIQUE (room),
	UNIQUE (participant),
	UNIQUE (provider_call_id)
)""")
    op.execute("CREATE INDEX ix_call_attempt_state ON claim_call_attempts (state, created_at)")
    op.execute("""CREATE TABLE claim_call_events (
	id VARCHAR(128) NOT NULL,
	attempt_id UUID NOT NULL,
	kind VARCHAR(64) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(attempt_id) REFERENCES claim_call_attempts (id)
)""")
    op.execute("CREATE INDEX ix_claim_call_events_attempt_id ON claim_call_events (attempt_id)")
    op.execute("""CREATE TABLE claim_call_commands (
	id UUID NOT NULL,
	project_id UUID NOT NULL,
	request_id UUID NOT NULL,
	actor_id UUID NOT NULL,
	request_key VARCHAR(128) NOT NULL,
	input_hash VARCHAR(64) NOT NULL,
	action VARCHAR(32) NOT NULL,
	reason VARCHAR(200) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_call_command_key UNIQUE (project_id, request_key),
	FOREIGN KEY(project_id) REFERENCES projects (id),
	FOREIGN KEY(request_id) REFERENCES claim_call_requests (id),
	FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT
)""")


def downgrade() -> None:
    op.drop_table("claim_call_commands")
    op.drop_table("claim_call_events")
    op.drop_table("claim_call_attempts")
    op.drop_table("claim_call_requests")
    op.drop_constraint("uq_claim_attempt_call_scope", "claim_sessions", type_="unique")
    op.drop_constraint("uq_runtime_call_scope", "sessions", type_="unique")
    op.drop_constraint("uq_version_call_scope", "agent_versions", type_="unique")
