"""Explicit sequential business intakes preserve completed history and terminal guards."""
# ruff: noqa: F811

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from tests.integration.claims.test_browser_intake import intake, start  # noqa: F401
from tests.integration.claims.test_customer_delivery import delivery, login  # noqa: F401
from tests.integration.claims.test_runtime import bound  # noqa: F401

from xymphony_api.claims.access_models import CustomerOperationRow
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.customer_access import CustomerClaimService
from xymphony_api.claims.intake import CustomerIntake, NewConversation, submission
from xymphony_api.claims.messaging import decrypt
from xymphony_api.claims.models import ClaimRequestRow, ClaimSessionRow
from xymphony_api.claims.notification_models import NotificationRow
from xymphony_api.claims.review_models import ReviewOperationRow
from xymphony_api.errors import ConflictError
from xymphony_api.models import ConversationMessageRow, SessionRow
from xymphony_api.worker_coordination import WorkerCoordinator

ENDPOINT = "/v1/customer/claim/voice-new"


def completed(d, headers):
    first = start(d, headers)
    ended = d["client"].post(
        "/v1/customer/claim/voice-end", headers=headers, json={"room_name": first["room_name"]}
    )
    assert ended.status_code == 200
    return first


def body(first):
    return {
        "request_id": str(uuid4()),
        "previous_session_id": first["session_id"],
        "authorize_new_conversation": True,
    }


@pytest.mark.parametrize("revoke_owner", [False, True])
def test_replacement_customer_can_prepare_only_a_revoked_owners_completed_intake(
    intake, revoke_owner
):
    d = intake
    headers = login(d)
    first = completed(d, headers)
    base = f"/v1/projects/{d['project']}/claims/{d['claim']}"
    snapshot = d["client"].get("/v1/customer/claim").json()
    with d["factory"].begin() as sql:
        sql.get(NotificationRow, d["notification"]).created_at = utcnow() - timedelta(seconds=2)
    result = d["client"].post(
        base + "/access-links",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "channel": "sms",
            "expected_claim_revision": snapshot["claim"]["revision"],
            "reason": "Isolated replacement customer regression",
            "consent_reference": "synthetic-test",
        },
    )
    assert result.status_code == 201
    with d["factory"]() as sql:
        notification = sql.get(
            NotificationRow, UUID(result.json()["notification"]["notification_id"]))
        d["token"] = decrypt(d["settings"], notification.ciphertext, notification.key_id)
    if revoke_owner:
        assert d["client"].post(
            base + f"/access-links/{d['grant']}/revoke",
            headers={"Idempotency-Key": uuid4().hex},
            json={"reason": "Explicit synthetic operator handoff"},
        ).status_code == 200
    d["client"].cookies.clear()  # A different browser must not inherit the old cookie.
    headers = login(d)
    status = d["client"].get("/v1/customer/claim/voice").json()
    request = body(first)
    prepared = d["client"].post(ENDPOINT, headers=headers, json=request)
    if revoke_owner:
        assert status["status"] == "completed" and status["settled"]
        assert prepared.status_code == 200, prepared.json()
        assert prepared.json()["session_id"] != first["session_id"]
        assert d["client"].post(ENDPOINT, headers=headers, json=request).json() == prepared.json()
    else:
        assert status == {"session_id": None, "status": "recovery_required"}
        assert prepared.status_code == 409
        assert prepared.json()["code"] == "intake_owned_elsewhere"
    with d["factory"]() as sql:
        old = sql.get(SessionRow, UUID(first["session_id"]))
        assert old.status == "completed" and old.livekit_room is None
        assert sql.scalar(select(func.count()).select_from(ClaimSessionRow).where(
            ClaimSessionRow.claim_id == d["claim"]
        )) == (2 if revoke_owner else 1)


def test_explicit_new_intake_retains_terminal_guard_history_and_claim_form(intake):
    d = intake
    headers = login(d)
    first = completed(d, headers)
    before = d["client"].get("/v1/customer/claim").json()
    message_id = uuid4()
    with d["factory"].begin() as sql:
        old = sql.get(SessionRow, UUID(first["session_id"]))
        sql.add(
            ConversationMessageRow(
                id=message_id,
                session_id=old.id,
                turn_id=uuid4(),
                organization_id=old.organization_id,
                role="user",
                status="committed",
                sequence=1,
                parts=[{"type": "text", "payload": {"text": "Immutable first intake"}}],
            )
        )
    with d["factory"]() as sql:
        old = sql.get(SessionRow, UUID(first["session_id"]))
        old_state = (old.status, old.agent_version_id, old.ended_at)
        receipt = CustomerIntake(
            CustomerClaimService(sql, d["client"].cookies.get("xymphony_claim_session"))
        ).current()
        old_receipt, old_result = receipt.id, dict(receipt.result)
    blocked = d["client"].post(
        "/v1/customer/claim/voice-token", headers=headers, json={"connection_id": str(uuid4())}
    )
    assert blocked.status_code == 409 and blocked.json()["code"] == "intake_ended"
    request = body(first)
    created = d["client"].post(ENDPOINT, headers=headers, json=request)
    assert created.status_code == 200, created.text
    assert created.json()["session_id"] != first["session_id"]
    assert d["client"].post(ENDPOINT, headers=headers, json=request).json() == created.json()
    changed = d["client"].post(
        ENDPOINT, headers=headers, json={**request, "previous_session_id": str(uuid4())}
    )
    assert changed.status_code == 409 and changed.json()["code"] == "idempotency_conflict"
    second = start(d, headers)
    assert second["session_id"] == created.json()["session_id"]
    after = d["client"].get("/v1/customer/claim").json()
    assert before["form"] == after["form"]
    assert d["client"].get("/v1/customer/claim/voice/messages").json()["items"] == [
        {"role": "user", "content": "Immutable first intake"}
    ]
    with d["factory"]() as sql:
        old = sql.get(SessionRow, UUID(first["session_id"]))
        assert (old.status, old.agent_version_id, old.ended_at) == old_state
        assert sql.get(CustomerOperationRow, old_receipt).result == old_result
        assert sql.get(ConversationMessageRow, message_id).status == "committed"
        assert submission(sql, d["claim"]) is None
        attempts = sql.scalars(
            select(ClaimSessionRow)
            .where(ClaimSessionRow.claim_id == d["claim"])
            .order_by(ClaimSessionRow.attempt_number)
        ).all()
        assert [a.status for a in attempts] == ["completed", "pending"]
    assert d["client"].post(ENDPOINT, headers=headers, json=body(first)).status_code == 409
    assert (
        d["client"]
        .post(
            "/v1/customer/claim/voice-end",
            headers=headers,
            json={"room_name": second["room_name"]},
        )
        .status_code
        == 200
    )
    assert d["client"].post(ENDPOINT, headers=headers, json=request).json() == created.json()
    with d["factory"]() as sql:
        attempts = sql.scalars(
            select(ClaimSessionRow).where(ClaimSessionRow.claim_id == d["claim"])
        ).all()
        assert len(attempts) == 2 and all(a.status == "completed" for a in attempts)
        assert submission(sql, d["claim"]) is None


@pytest.mark.parametrize(
    "barrier,code",
    [
        ("failed", "intake_not_completed"),
        ("terminated", "intake_not_completed"),
        ("submitted", "intake_submitted"),
        ("cancelled_claim", "claim_terminal"),
    ],
)
def test_new_refuses_failed_terminated_submitted_or_terminal_claim(intake, barrier, code):
    d = intake
    headers = login(d)
    first = completed(d, headers)
    with d["factory"].begin() as sql:
        if barrier in {"failed", "terminated"}:
            sql.get(SessionRow, UUID(first["session_id"])).status = barrier
        elif barrier == "cancelled_claim":
            sql.get(ClaimRequestRow, d["claim"]).status = "cancelled"
        else:
            # Seed a prior submission receipt; this action never submits anything.
            sql.add(
                ReviewOperationRow(
                    claim_id=d["claim"],
                    project_id=d["project"],
                    principal="offline-test",
                    request_key="prior-submission",
                    input_hash="0" * 64,
                    result={"kind": "intake_submission"},
                )
            )
    response = d["client"].post(ENDPOINT, headers=headers, json=body(first))
    assert response.status_code == 409 and response.json()["code"] == code
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ClaimSessionRow)
                .where(ClaimSessionRow.claim_id == d["claim"])
            )
            == 1
        )


@pytest.mark.parametrize("authorization", [None, False, 1, "true"])
def test_new_requires_literal_authorization(intake, authorization):
    d = intake
    headers = login(d)
    request = {"request_id": str(uuid4()), "previous_session_id": str(uuid4())}
    if authorization is not None:
        request["authorize_new_conversation"] = authorization
    assert d["client"].post(ENDPOINT, headers=headers, json=request).status_code == 422


def test_new_checks_csrf_context_active_and_settling(intake):
    d = intake
    headers = login(d)
    first = start(d, headers)
    request = body(first)
    assert (
        d["client"]
        .post(ENDPOINT, headers={**headers, "X-CSRF-Token": "wrong"}, json=request)
        .status_code
        == 403
    )
    assert (
        d["client"]
        .post(ENDPOINT, headers={**headers, "X-Claim-Context": str(uuid4())}, json=request)
        .status_code
        == 409
    )
    assert (
        d["client"].post(ENDPOINT, headers=headers, json=request).json()["code"]
        == "intake_not_completed"
    )
    with d["factory"]() as sql:
        runtime = sql.get(SessionRow, UUID(first["session_id"]))
    coordinator = WorkerCoordinator(d["factory"])
    worker = coordinator.register(
        organization_id=runtime.organization_id,
        project_id=d["project"],
        identity="sequential-offline",
    )
    assert coordinator.claim(worker, runtime.id)
    generation = coordinator.generation(worker, runtime.id)
    d["client"].post(
        "/v1/customer/claim/voice-end", headers=headers, json={"room_name": first["room_name"]}
    )
    rejected = d["client"].post(ENDPOINT, headers=headers, json=request)
    assert rejected.status_code == 409 and rejected.json()["code"] == "claim_voice_settling"
    coordinator.release(worker, runtime.id, generation)
    assert d["client"].post(ENDPOINT, headers=headers, json=request).status_code == 200


@pytest.mark.parametrize("same_request", [True, False])
def test_concurrent_new_actions_create_exactly_one_attempt(intake, same_request):
    d = intake
    headers = login(d)
    first = completed(d, headers)
    request = NewConversation(**body(first))
    secret = d["client"].cookies.get("xymphony_claim_session")

    def create(index):
        current = (
            request
            if same_request or index == 0
            else request.model_copy(update={"request_id": uuid4()})
        )
        try:
            with d["factory"].begin() as sql:
                sql.execute(text("SET LOCAL lock_timeout = '5s'"))
                return CustomerIntake(CustomerClaimService(sql, secret)).new_conversation(current)
        except ConflictError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(create, range(2)))
    if same_request:
        assert results[0] == results[1]
    else:
        assert sum(isinstance(r, dict) for r in results) == 1
        assert "stale_intake" in results
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ClaimSessionRow)
                .where(ClaimSessionRow.claim_id == d["claim"])
            )
            == 2
        )
