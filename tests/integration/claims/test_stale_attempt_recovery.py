"""Lifecycle recovery for a stale, uncertain customer voice attempt."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.testclient import TestClient
from tests.helpers import llm_binding, stt_binding, tts_binding

from xymphony_api.claims.access_models import (
    AccessGrantRow,
    ClaimEventRow,
    CustomerOperationRow,
    CustomerSessionRow,
)
from xymphony_api.claims.contracts import AttemptStatus
from xymphony_api.claims.customer_access import CustomerClaimService, secret_digest
from xymphony_api.claims.intake import CustomerIntake, assert_claim_runtime_idle
from xymphony_api.claims.models import ClaimFormRow, ClaimOperationRow, ClaimSessionRow
from xymphony_api.errors import ConflictError
from xymphony_api.models import (
    AgentRow,
    AgentVersionRow,
    ConversationMessageRow,
    ProjectRow,
    SessionRow,
    TurnReceiptRow,
    WorkerAssignmentRow,
    WorkerRow,
)
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_api.worker_coordination import WorkerCoordinator


@pytest.fixture
def stale_attempt(
    client: TestClient,
    db_session: Session,
    identity: tuple[UUID, UUID],
    project_id: str,
) -> dict[str, Any]:
    """Build a realistic stale attempt exclusively in the isolated integration DB."""
    actor, project = identity
    registered = client.post(
        f"/v1/projects/{project_id}/claims",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "requester_name": "Synthetic Recovery Claimant",
            "contact_phone": "+14155550128",
            "assistance_mode": "immediate",
        },
    )
    assert registered.status_code == 201, registered.text
    snapshot = registered.json()["snapshot"]
    claim_id = UUID(snapshot["claim"]["claim_id"])
    claim_url = f"/v1/projects/{project_id}/claims/{claim_id}"

    transitioned = client.post(
        claim_url + "/transitions",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": 1, "target": "in_progress"},
    )
    assert transitioned.status_code == 200, transitioned.text

    organization_id = db_session.scalar(
        select(ProjectRow.organization_id).where(ProjectRow.id == project)
    )
    agent = AgentRow(
        id=uuid4(), organization_id=organization_id, project_id=project, name="Recovery test"
    )
    db_session.add(agent)
    db_session.flush()
    version = AgentVersionRow(
        id=uuid4(),
        organization_id=organization_id,
        project_id=project,
        agent_id=agent.id,
        version_n=1,
        status="published",
        published_at=datetime.now(UTC),
        instructions="Synthetic test only",
        llm=llm_binding().model_dump(mode="json"),
        stt=stt_binding().model_dump(mode="json"),
        tts=tts_binding().model_dump(mode="json"),
        config_hash="b" * 64,
        tools=[{"tool_name": "propose_claim_fields", "enabled": True}],
    )
    db_session.add(version)
    runtime = SessionRow(
        id=uuid4(),
        organization_id=organization_id,
        project_id=project,
        agent_id=agent.id,
        agent_version_id=version.id,
        config_hash=version.config_hash,
        status="paused",
        channel="playground",
        error_code="context_budget_exceeded",
    )
    db_session.add(runtime)
    db_session.commit()

    created = client.post(
        claim_url + "/sessions",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": 2, "runtime_session_id": str(runtime.id)},
    )
    assert created.status_code == 201, created.text
    attempt_id = UUID(created.json()["claim_session"]["claim_session_id"])

    turn_id = uuid4()
    worker = WorkerRow(
        id=uuid4(),
        organization_id=organization_id,
        project_id=project,
        identity="stale-recovery-test-worker",
        process_id=None,
        status="active",
        capacity=1,
        heartbeat_at=datetime.now(UTC),
        lease_expires_at=datetime.now(UTC) + timedelta(minutes=2),
    )
    form_before = db_session.scalar(
        select(ClaimFormRow).where(ClaimFormRow.claim_id == claim_id)
    )
    assert form_before is not None
    original_form_revision = form_before.revision
    original_fields = dict(form_before.fields)
    assignment_generation = 7
    expired_at = datetime.now(UTC) - timedelta(minutes=1)
    db_session.add(worker)
    db_session.flush()
    db_session.add(
        WorkerAssignmentRow(
            session_id=runtime.id,
            worker_id=worker.id,
            project_id=project,
            lease_expires_at=expired_at,
            generation=assignment_generation,
        )
    )
    db_session.add(
        TurnReceiptRow(
            id=turn_id,
            session_id=runtime.id,
            project_id=project,
            organization_id=organization_id,
            request_key="voice:" + str(turn_id),
            input_hash=None,
            status="uncertain",
            response=None,
            error_category="context_budget_exceeded",
            lease_expires_at=expired_at,
            created_at=expired_at - timedelta(minutes=1),
            updated_at=expired_at,
        )
    )
    db_session.commit()

    return {
        "claim_id": claim_id,
        "claim_url": claim_url,
        "claim_revision": created.json()["snapshot"]["claim"]["revision"],
        "form_revision": original_form_revision,
        "form_fields": original_fields,
        "attempt_id": attempt_id,
        "attempt_revision": 1,
        "runtime_id": runtime.id,
        "turn_id": turn_id,
        "worker_id": worker.id,
        "generation": assignment_generation,
        "project": project,
    }


def recovery_request(
    client: TestClient,
    project_id: str,
    stale: dict[str, Any],
    *,
    key: str | None = None,
    **body_overrides: Any,
) -> Any:
    body = {
        "expected_claim_revision": stale["claim_revision"],
        "expected_attempt_revision": stale["attempt_revision"],
        "expected_runtime_session_id": str(stale["runtime_id"]),
        **body_overrides,
    }
    return client.post(
        f"/v1/projects/{project_id}/claims/{stale['claim_id']}/sessions/"
        f"{stale['attempt_id']}/recover-failed-runtime",
        headers={"Idempotency-Key": key or uuid4().hex},
        json=body,
    )


def test_recovery_is_atomic_audited_idempotent_and_fences_every_writer(
    client: TestClient,
    db_session: Session,
    test_engine: Engine,
    stale_attempt: dict[str, Any],
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = stale_attempt
    key = uuid4().hex
    response = recovery_request(client, project_id, stale, key=key)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["snapshot"]["claim"]["status"] == "in_progress"
    assert result["snapshot"]["claim"]["revision"] == stale["claim_revision"] + 1
    assert result["snapshot"]["form"]["form_revision"] == stale["form_revision"]
    assert result["claim_session"]["status"] == "failed"
    assert result["claim_session"]["revision"] == stale["attempt_revision"] + 1
    evidence = result["operation"]["change"]["recovery"]
    assert evidence["failure_code"] == "context_budget_exceeded"
    assert evidence["turn_receipt_id"] == str(stale["turn_id"])
    assert evidence["turn_outcome"] == "uncertain"
    assert evidence["worker_assignment_present"] is True
    assert evidence["worker_lease_expired"] is True
    assert evidence["worker_lease_revoked"] is True
    assert evidence["worker_assignment_generation_before"] == stale["generation"]
    assert evidence["worker_assignment_generation_after"] == stale["generation"] + 1
    assert evidence["form_revision_unchanged"] is True

    replay = recovery_request(client, project_id, stale, key=key)
    assert replay.status_code == 200
    assert replay.json() == result
    conflict = recovery_request(
        client, project_id, stale, key=key, expected_attempt_revision=2
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "claim_idempotency_conflict"

    db_session.expire_all()
    attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
    runtime = db_session.get(SessionRow, stale["runtime_id"])
    receipt = db_session.get(TurnReceiptRow, stale["turn_id"])
    form = db_session.scalar(
        select(ClaimFormRow).where(ClaimFormRow.claim_id == stale["claim_id"])
    )
    assignment = db_session.get(WorkerAssignmentRow, stale["runtime_id"])
    assert attempt is not None and attempt.status == "failed" and attempt.ended_at is not None
    assert runtime is not None and runtime.status == "failed" and runtime.ended_at is not None
    assert runtime.end_reason == "error" and runtime.error_code == "context_budget_exceeded"
    assert runtime.livekit_room is None
    assert receipt is not None
    assert (receipt.status, receipt.error_category, receipt.response) == (
        "uncertain",
        "context_budget_exceeded",
        None,
    )
    assert form is not None
    assert form.revision == stale["form_revision"]
    assert form.fields == stale["form_fields"]
    assert assignment is not None
    assert assignment.generation == stale["generation"] + 1
    assert assignment.lease_expires_at <= datetime.now(UTC)

    operations = db_session.scalars(
        select(ClaimOperationRow).where(
            ClaimOperationRow.claim_id == stale["claim_id"],
            ClaimOperationRow.action == "attempt_failure_recovered",
        )
    ).all()
    assert len(operations) == 1
    assert operations[0].result["operation"]["change"]["recovery"] == evidence
    events = db_session.execute(
        select(ClaimEventRow.payload)
        .where(ClaimEventRow.claim_id == stale["claim_id"])
        .order_by(ClaimEventRow.sequence)
    ).scalars().all()
    assert [event["changes"] for event in events][-1] == ["attempt_recovery"]

    # Intake's real admission predicate now permits another attempt, but no new
    # attempt is created by this test. A later authorized customer action owns that.
    assert_claim_runtime_idle(db_session, stale["claim_id"], stale["project"])

    resumed = client.post(
        f"/v1/projects/{project_id}/sessions/{stale['runtime_id']}/resume"
    )
    assert resumed.status_code == 409
    assert resumed.json()["code"] == "session_ended"
    boundary = PostgresTurnBoundary(
        sessionmaker(test_engine),
        session_id=stale["runtime_id"],
        project_id=stale["project"],
    )
    with pytest.raises(ConflictError, match="cannot accept messages"):
        boundary.begin(uuid4())

    coordinator = WorkerCoordinator(sessionmaker(test_engine))
    assert coordinator.claim(stale["worker_id"], stale["runtime_id"]) is False
    assert coordinator.heartbeat(
        stale["worker_id"], stale["runtime_id"], generation=stale["generation"]
    ) is False
    with sessionmaker(test_engine).begin() as sql:
        with pytest.raises(RuntimeError, match="assignment ownership lost"):
            WorkerCoordinator.assert_owner(
                sql,
                stale["worker_id"],
                stale["runtime_id"],
                stale["generation"],
            )

    # A delayed worker error callback for the old room cannot overwrite failure.
    from xymphony_runtime_worker.main import mark_worker_failed

    monkeypatch.setattr(
        "xymphony_runtime_worker.main.get_session_factory",
        lambda _settings: sessionmaker(test_engine),
    )
    mark_worker_failed(stale["runtime_id"], "stale-claim-room")
    db_session.expire_all()
    runtime = db_session.get(SessionRow, stale["runtime_id"])
    assert runtime is not None and runtime.status == "failed"
    assert runtime.error_code == "context_budget_exceeded"


def test_pending_and_in_progress_attempts_still_block_duplicate_intake(
    client: TestClient,
    db_session: Session,
    stale_attempt: dict[str, Any],
) -> None:
    stale = stale_attempt
    with pytest.raises(ConflictError, match="Another claim conversation is active"):
        assert_claim_runtime_idle(db_session, stale["claim_id"], stale["project"])

    transitioned = client.post(
        f"{stale['claim_url']}/sessions/{stale['attempt_id']}/transitions",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "expected_claim_revision": stale["claim_revision"],
            "expected_attempt_revision": stale["attempt_revision"],
            "target": "in_progress",
        },
    )
    assert transitioned.status_code == 200, transitioned.text
    db_session.expire_all()
    with pytest.raises(ConflictError, match="Another claim conversation is active"):
        assert_claim_runtime_idle(db_session, stale["claim_id"], stale["project"])


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        ("active_lease", "claim_recovery_worker_active"),
        ("active_runtime", "claim_recovery_state_conflict"),
        ("successful_turn", "claim_recovery_evidence_missing"),
        ("successful_assistant", "claim_recovery_outcome_conflict"),
        ("interrupted_assistant", "claim_recovery_outcome_conflict"),
        ("completed_attempt", "claim_recovery_state_conflict"),
        ("cancelled_attempt", "claim_recovery_state_conflict"),
    ],
)
def test_recovery_rejects_active_or_conflicting_state(
    client: TestClient,
    db_session: Session,
    stale_attempt: dict[str, Any],
    project_id: str,
    mutate: str,
    expected_code: str,
) -> None:
    stale = stale_attempt
    if mutate == "active_lease":
        assignment = db_session.get(WorkerAssignmentRow, stale["runtime_id"])
        assert assignment is not None
        assignment.lease_expires_at = datetime.now(UTC) + timedelta(minutes=2)
    elif mutate == "active_runtime":
        runtime = db_session.get(SessionRow, stale["runtime_id"])
        assert runtime is not None
        runtime.status = "active"
    elif mutate == "successful_turn":
        receipt = db_session.get(TurnReceiptRow, stale["turn_id"])
        assert receipt is not None
        receipt.status = "completed"
        receipt.response = "Synthetic completed result"
    elif mutate in {"successful_assistant", "interrupted_assistant"}:
        runtime = db_session.get(SessionRow, stale["runtime_id"])
        assert runtime is not None
        db_session.add(
            ConversationMessageRow(
                session_id=runtime.id,
                turn_id=stale["turn_id"],
                organization_id=runtime.organization_id,
                role="assistant",
                status="interrupted" if mutate == "interrupted_assistant" else "committed",
                parts=[{"type": "text", "payload": {"text": "Synthetic output"}}],
                sequence=1,
            )
        )
    elif mutate == "cancelled_attempt":
        attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
        assert attempt is not None
        attempt.status = AttemptStatus.CANCELLED.value
        attempt.revision += 1
        attempt.ended_at = datetime.now(UTC)
    else:
        attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
        assert attempt is not None
        attempt.status = AttemptStatus.COMPLETED.value
        attempt.revision += 1
        attempt.started_at = datetime.now(UTC)
        attempt.ended_at = datetime.now(UTC)
    db_session.commit()

    response = recovery_request(client, project_id, stale)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == expected_code
    db_session.expire_all()
    attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
    runtime = db_session.get(SessionRow, stale["runtime_id"])
    assert attempt is not None and attempt.status != "failed"
    assert runtime is not None
    assert runtime.status == ("active" if mutate == "active_runtime" else "paused")


def test_recovery_requires_matching_runtime_and_fresh_claim_revision(
    client: TestClient,
    db_session: Session,
    stale_attempt: dict[str, Any],
    project_id: str,
) -> None:
    stale = stale_attempt
    wrong_runtime = recovery_request(
        client, project_id, stale, expected_runtime_session_id=str(uuid4())
    )
    assert wrong_runtime.status_code == 409
    assert wrong_runtime.json()["code"] == "claim_recovery_scope_mismatch"

    stale_revision = recovery_request(
        client,
        project_id,
        stale,
        expected_claim_revision=stale["claim_revision"] - 1,
    )
    assert stale_revision.status_code == 409
    assert stale_revision.json()["code"] == "claim_revision_conflict"
    db_session.expire_all()
    attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
    runtime = db_session.get(SessionRow, stale["runtime_id"])
    assert attempt is not None and attempt.status == "pending"
    assert runtime is not None and runtime.status == "paused"


def test_concurrent_same_key_recovery_creates_one_audit_receipt(
    client: TestClient,
    db_session: Session,
    stale_attempt: dict[str, Any],
    project_id: str,
) -> None:
    stale = stale_attempt
    key = uuid4().hex

    def invoke() -> Any:
        return recovery_request(client, project_id, stale, key=key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: invoke(), range(2)))
    assert [response.status_code for response in responses] == [200, 200]
    assert responses[0].json() == responses[1].json()
    db_session.expire_all()
    operations = db_session.scalars(
        select(ClaimOperationRow).where(
            ClaimOperationRow.claim_id == stale["claim_id"],
            ClaimOperationRow.action == "attempt_failure_recovered",
        )
    ).all()
    assert len(operations) == 1


def test_customer_intake_can_prepare_new_attempt_after_recovery(
    client: TestClient,
    db_session: Session,
    test_engine: Engine,
    stale_attempt: dict[str, Any],
    project_id: str,
    identity: tuple[UUID, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stale = stale_attempt
    recovered = recovery_request(client, project_id, stale)
    assert recovered.status_code == 200, recovered.text

    # Isolated customer principal and browser-intake receipt; the real customer
    # authentication check is exercised without issuing a link or contacting a provider.
    actor, _ = identity
    secret = "synthetic-test-customer-session-secret"
    now = datetime.now(UTC)
    grant = AccessGrantRow(
        project_id=stale["project"],
        claim_id=stale["claim_id"],
        generation=1,
        token_hash=secret_digest("synthetic-token-hash-only"),
        issued_by=actor,
        expires_at=now + timedelta(hours=1),
    )
    db_session.add(grant)
    db_session.flush()
    customer = CustomerSessionRow(
        grant_id=grant.id,
        project_id=stale["project"],
        claim_id=stale["claim_id"],
        generation=grant.generation,
        secret_hash=secret_digest(secret),
        csrf_hash=secret_digest("synthetic-csrf-hash"),
        expires_at=now + timedelta(hours=1),
    )
    db_session.add(customer)
    db_session.flush()
    db_session.add(
        CustomerOperationRow(
            claim_id=stale["claim_id"],
            project_id=stale["project"],
            customer_session_id=customer.id,
            request_key="browser-intake:" + str(uuid4()),
            input_hash="a" * 64,
            result={"kind": "browser_intake", "runtime_session_id": str(stale["runtime_id"])},
        )
    )
    db_session.commit()
    # Use the existing immutable test version, not a user-controlled selection.
    recovered_runtime = db_session.get(SessionRow, stale["runtime_id"])
    assert recovered_runtime is not None
    monkeypatch.setenv(
        "CUSTOMER_VOICE_VERSIONS",
        json.dumps({str(stale["project"]): str(recovered_runtime.agent_version_id)}),
    )
    with sessionmaker(test_engine).begin() as sql:
        customer_intake = CustomerIntake(CustomerClaimService(sql, secret))
        new_runtime = customer_intake.prepare(uuid4())
        new_runtime_id = new_runtime.id

    db_session.expire_all()
    old_attempt = db_session.get(ClaimSessionRow, stale["attempt_id"])
    assert old_attempt is not None and old_attempt.status == "failed"
    new_attempts = db_session.scalars(
        select(ClaimSessionRow).where(
            ClaimSessionRow.claim_id == stale["claim_id"],
            ClaimSessionRow.id != stale["attempt_id"],
        )
    ).all()
    assert len(new_attempts) == 1
    assert new_attempts[0].status == "pending"
    assert new_attempts[0].runtime_session_id == new_runtime_id
