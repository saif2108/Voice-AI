"""Durable human escalation, exclusive ownership and safe audit history."""

from alembic import op

revision = "0037_claim_handoffs"
down_revision = "0036_claim_call_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "\nCREATE TABLE claim_handoffs (\n\tid UUID NOT NULL, \n\tattempt_id UUID NOT NULL, \n\tproject_id UUID NOT NULL, \n\tclaim_id UUID NOT NULL, \n\tsource VARCHAR(32) NOT NULL, \n\tstate VARCHAR(16) NOT NULL, \n\trevision INTEGER NOT NULL, \n\towner_id UUID, \n\toperator_identity VARCHAR(128), \n\tprovider_id VARCHAR(256), \n\terror_code VARCHAR(64), \n\trelease_requested_at TIMESTAMP WITH TIME ZONE, \n\tintent_at TIMESTAMP WITH TIME ZONE, \n\tprovider_accepted_at TIMESTAMP WITH TIME ZONE, \n\thuman_joined_at TIMESTAMP WITH TIME ZONE, \n\tai_yielded_at TIMESTAMP WITH TIME ZONE, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(attempt_id, project_id, claim_id) REFERENCES claim_call_attempts (id, project_id, claim_id), \n\tUNIQUE (attempt_id), \n\tUNIQUE (id, project_id), \n\tCHECK (revision > 0), \n\tCHECK (state IN ('pending','accepted','preparing','inviting','waiting','active','releasing','released','rejected','cancelled','expired','failed','unavailable','uncertain','ended')), \n\tCHECK (source IN ('customer_request','agent_request','runtime_failure','policy_threshold','operator_request')), \n\tFOREIGN KEY(owner_id) REFERENCES users (id), \n\tUNIQUE (operator_identity), \n\tUNIQUE (provider_id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_handoff_queue ON claim_handoffs (project_id, state, updated_at)")
    op.execute(
        "\nCREATE TABLE claim_handoff_audit (\n\tid UUID NOT NULL, \n\thandoff_id UUID NOT NULL, \n\tproject_id UUID NOT NULL, \n\tactor_id UUID, \n\tactor_kind VARCHAR(16) NOT NULL, \n\trequest_key VARCHAR(128) NOT NULL, \n\tinput_hash VARCHAR(64) NOT NULL, \n\taction VARCHAR(32) NOT NULL, \n\treason VARCHAR(32) NOT NULL, \n\tresult JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(handoff_id, project_id) REFERENCES claim_handoffs (id, project_id), \n\tUNIQUE (project_id, request_key), \n\tFOREIGN KEY(actor_id) REFERENCES users (id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_handoff_audit ON claim_handoff_audit (handoff_id, created_at)")


def downgrade() -> None:
    op.drop_table("claim_handoff_audit")
    op.drop_table("claim_handoffs")
