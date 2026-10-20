"""Attempt media, consent audit and supervisor analyses. Private bytes live outside SQL."""

from alembic import op

revision = "0036_claim_call_media"
down_revision = "0035_claim_review_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_call_attempt_media_scope", "claim_call_attempts", ["id", "project_id", "claim_id"]
    )
    op.create_unique_constraint(
        "uq_call_attempt_operation_scope", "claim_call_attempts", ["id", "project_id"]
    )
    op.create_index(
        "ix_call_attempt_scope_time", "claim_call_attempts", ["project_id", "created_at", "id"]
    )
    op.create_index(
        "ix_call_request_scope_time", "claim_call_requests", ["project_id", "created_at", "id"]
    )
    op.execute(
        "\nCREATE TABLE claim_call_media (\n\tattempt_id UUID NOT NULL, \n\tproject_id UUID NOT NULL, \n\tclaim_id UUID NOT NULL, \n\trevision INTEGER NOT NULL, \n\tconsent VARCHAR(16) NOT NULL, \n\trecording_state VARCHAR(24) NOT NULL, \n\tprovider VARCHAR(32), \n\tprovider_id VARCHAR(128), \n\tstart_intent_at TIMESTAMP WITH TIME ZONE, \n\tobject_key VARCHAR(64), \n\tcontent_hash VARCHAR(64), \n\tsize INTEGER, \n\tmedia_type VARCHAR(32), \n\terror_code VARCHAR(64), \n\ttranscript_source VARCHAR(32) NOT NULL, \n\ttranscript_state VARCHAR(16) NOT NULL, \n\ttranscript_revision INTEGER NOT NULL, \n\ttranscript_hash VARCHAR(64), \n\tmessage_sequence INTEGER NOT NULL, \n\tsource_incomplete BOOLEAN NOT NULL, \n\taudio_state VARCHAR(16) NOT NULL, \n\taudio_provider VARCHAR(32), \n\taudio_revision INTEGER NOT NULL, \n\taudio_attempts INTEGER NOT NULL, \n\taudio_recording_hash VARCHAR(64), \n\taudio_result_hash VARCHAR(64), \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (attempt_id), \n\tFOREIGN KEY(attempt_id, project_id, claim_id) REFERENCES claim_call_attempts (id, project_id, claim_id), \n\tCHECK (consent IN ('unknown','requested','granted','denied','withdrawn')), \n\tCHECK (recording_state IN ('not_requested','awaiting_consent','queued','recording','processing','available','failed','unavailable','deleted','expired')), \n\tCHECK (transcript_state IN ('pending','partial','complete','unavailable','deleted','expired')), \n\tCHECK (revision > 0 AND transcript_revision >= 0 AND message_sequence >= 0), \n\tCHECK (audio_revision >= 0 AND audio_attempts BETWEEN 0 AND 3), \n\tCHECK (audio_state IN ('pending','processing','partial','complete','failed','unavailable','deleted','expired')), \n\tUNIQUE (provider_id)\n)\n\n"
    )
    op.execute("CREATE INDEX ix_call_media_poll ON claim_call_media (updated_at, attempt_id)")
    op.execute(
        "CREATE INDEX ix_call_media_retention ON claim_call_media (expires_at, recording_state)"
    )
    op.execute(
        "CREATE INDEX ix_call_media_scope ON claim_call_media (project_id, claim_id, updated_at)"
    )
    op.execute(
        "\nCREATE TABLE claim_transcript_segments (\n\tid UUID NOT NULL, \n\tattempt_id UUID NOT NULL, \n\tsource_id VARCHAR(128) NOT NULL, \n\tsource VARCHAR(32) NOT NULL, \n\tsequence INTEGER NOT NULL, \n\tspeaker VARCHAR(16) NOT NULL, \n\ttext VARCHAR(16000) NOT NULL, \n\tstart_ms INTEGER, \n\tend_ms INTEGER, \n\tlanguage VARCHAR(16), \n\tconfidence FLOAT, \n\tPRIMARY KEY (id), \n\tUNIQUE (attempt_id, source, source_id), \n\tUNIQUE (attempt_id, source, sequence), \n\tCHECK (source IN ('runtime_conversation','audio_transcription')), \n\tCHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)), \n\tCHECK (speaker IN ('user','assistant','unknown') AND sequence > 0), \n\tFOREIGN KEY(attempt_id) REFERENCES claim_call_media (attempt_id)\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_claim_transcript_order ON claim_transcript_segments (attempt_id, sequence)"
    )
    op.execute(
        "\nCREATE TABLE claim_call_analyses (\n\tid UUID NOT NULL, \n\tattempt_id UUID NOT NULL, \n\tsource_revision INTEGER NOT NULL, \n\tsource_hash VARCHAR(64) NOT NULL, \n\tmethod VARCHAR(64) NOT NULL, \n\tresult JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (attempt_id, source_revision, method), \n\tFOREIGN KEY(attempt_id) REFERENCES claim_call_media (attempt_id)\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_call_analysis_recent ON claim_call_analyses (attempt_id, created_at)"
    )
    op.execute(
        "\nCREATE TABLE claim_call_media_operations (\n\tid UUID NOT NULL, \n\tproject_id UUID NOT NULL, \n\tattempt_id UUID NOT NULL, \n\tactor_id UUID NOT NULL, \n\trequest_key VARCHAR(128) NOT NULL, \n\tinput_hash VARCHAR(64) NOT NULL, \n\taction VARCHAR(32) NOT NULL, \n\treason VARCHAR(32) NOT NULL, \n\tresult JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (project_id, request_key), \n\tFOREIGN KEY(attempt_id, project_id) REFERENCES claim_call_attempts (id, project_id), \n\tFOREIGN KEY(project_id) REFERENCES projects (id), \n\tFOREIGN KEY(attempt_id) REFERENCES claim_call_attempts (id), \n\tFOREIGN KEY(actor_id) REFERENCES users (id)\n)\n\n"
    )
    op.execute(
        "CREATE INDEX ix_call_media_operations_recent ON claim_call_media_operations (attempt_id, created_at)"
    )


def downgrade() -> None:
    op.drop_table("claim_call_media_operations")
    op.drop_table("claim_call_analyses")
    op.drop_table("claim_transcript_segments")
    op.drop_table("claim_call_media")
    op.drop_index("ix_call_request_scope_time", table_name="claim_call_requests")
    op.drop_index("ix_call_attempt_scope_time", table_name="claim_call_attempts")
    op.drop_constraint("uq_call_attempt_operation_scope", "claim_call_attempts", type_="unique")
    op.drop_constraint("uq_call_attempt_media_scope", "claim_call_attempts", type_="unique")
