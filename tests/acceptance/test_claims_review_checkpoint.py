"""Selected existing assertions on the verified acceptance DB, rollback only.

This module reuses original tests rather than weakening their assertions. It does
not load the database-creating integration conftest as a pytest ancestor. Never
add concurrent-connection, migration, backup or pool-release tests to this wrapper:
their isolation assumptions differ from a single outer rollback transaction.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from tests.acceptance.test_post_call_persistence import (  # noqa: F401
    bound,
    calls,
    db_session,
    identity,
    test_engine,
    test_settings,
)
from tests.integration.claims.test_claims import (  # noqa: F401
    test_authority_fields_and_missing_keys_are_not_accepted,
    test_claim_and_attempt_lifecycles_are_separate,
    test_first_api_demonstration_persists_across_retrieval_and_attempts,
    test_future_preference_is_not_a_scheduled_call,
    test_idempotency_conflicts_and_scoped_operation_retrieval,
    test_money_clear_dependency_and_document_progress,
    test_roles_and_cross_project_access,
    test_validation_does_not_partially_persist,
)
from tests.integration.claims.test_customer_delivery import (  # noqa: F401
    delivery,
    test_customer_exchange_projection_csrf_edit_attest_and_staff_denial,
    test_mock_delivery_and_callback_order,
    test_rotation_revokes_sessions_and_old_link,
)
from tests.integration.claims.test_review_evidence import (  # noqa: F401
    test_complete_customer_confirmation_pdf_and_historical_export,
    test_pdf_failure_and_retry_from_same_snapshot,
    test_scanning_and_review_are_separate_and_block_readiness,
)
from tests.integration.claims.test_runtime import (  # noqa: F401
    test_atomic_batch_receipt_replay_and_canonical_reload,
    test_correction_after_context_load_wins,
    test_interruption_before_write_blocks_and_after_commit_preserves,
    test_simulated_conversation_runs_real_runtime_tool_and_persists,
)

from xymphony_api.auth import issue_token
from xymphony_api.config import get_settings
from xymphony_api.db import reset_engine
from xymphony_api.deps import get_db_session
from xymphony_api.main import create_app


@pytest.fixture
def project_id(identity):  # noqa: F811
    return str(identity[1])


@pytest.fixture
def client(test_settings, test_engine, identity, monkeypatch):  # noqa: F811
    # No request can opt into real telephony, upload or notification transport.
    for name in (
        "VOICE_ENABLED",
        "TELEPHONY_ENABLED",
        "MESSAGING_ENABLED",
        "CLAIM_MEDIA_ENABLED",
        "HANDOFF_ENABLED",
        "CLAIM_AUDIO_STT_ENABLED",
        "CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED",
    ):
        monkeypatch.setenv(name, "false")
    monkeypatch.setenv("DATABASE_URL", test_settings.database_url)
    get_settings.cache_clear()
    reset_engine()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    factory = sessionmaker(
        test_engine,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    # Customer admission deliberately commits in a separate production session.
    # Keep that path on the same outer rollback transaction in this wrapper too.
    monkeypatch.setattr(
        "xymphony_api.routes.customer_claims.get_session_factory", lambda _: factory
    )

    def database():
        # Match production session_scope: upload deliberately rolls back its
        # initial authorization transaction before streaming the request body.
        # A Session.begin() wrapper would incorrectly prohibit the next query.
        with factory() as sql:
            try:
                yield sql
                sql.commit()
            except Exception:
                sql.rollback()
                raise

    app.dependency_overrides[get_db_session] = database
    try:
        with TestClient(app) as http:
            http.headers["Authorization"] = "Bearer " + issue_token(identity[0], test_settings)
            yield http
    finally:
        app.dependency_overrides.clear()
        reset_engine()
        get_settings.cache_clear()
