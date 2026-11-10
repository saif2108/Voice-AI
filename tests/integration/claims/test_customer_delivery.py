"""Real isolated PostgreSQL; only messaging transport is mocked."""

import base64
import hashlib
import hmac
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import sessionmaker

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import (
    AccessGrantRow,
    ClaimEventRow,
    CustomerAttestationRow,
    CustomerRateRow,
)
from xymphony_api.claims.contracts import FieldUpdate, utcnow
from xymphony_api.claims.customer_access import (
    CustomerClaimService,
    authenticate,
    exchange,
    secret_digest,
)
from xymphony_api.claims.events import watermark
from xymphony_api.claims.messaging import (
    Accepted,
    Message,
    MessagingSettings,
    SendFailure,
    TwilioMessaging,
    decrypt,
    verify_twilio,
)
from xymphony_api.claims.notification_jobs import callback, execute_notification
from xymphony_api.claims.notification_models import (
    NotificationAttemptRow,
    NotificationEventRow,
    NotificationRow,
)
from xymphony_api.claims.notifications import LinkRequest, NotificationService
from xymphony_api.claims.service import ClaimService
from xymphony_api.claims.streams import read_events, reserve, stream
from xymphony_api.errors import AppError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import MembershipRow, ProjectRow

ORIGIN = "http://localhost:3002"


@pytest.fixture
def delivery(client, project_id, identity, test_engine, monkeypatch):
    # A configured developer account must never become the mock transport's
    # provider identity or authorize live sending in an offline fixture.
    for name in (
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_API_KEY_SID",
        "TWILIO_API_KEY_SECRET",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("MESSAGING_ENABLED", "false")
    phone = "+1415" + str(uuid4().int % 10000000).zfill(7)
    monkeypatch.setenv("CUSTOMER_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("CUSTOMER_COOKIE_SECURE", "false")
    monkeypatch.setenv("MESSAGING_KEYS", '{"v1":"' + Fernet.generate_key().decode() + '"}')
    monkeypatch.setenv("MESSAGING_DESTINATIONS", '{"' + phone + '":"US"}')
    monkeypatch.setenv("MESSAGING_ALLOWED_COUNTRIES", '["US"]')
    monkeypatch.setenv("MESSAGING_CHANNELS", '["sms","whatsapp"]')
    monkeypatch.setenv("MESSAGING_RESERVE_MICROUNITS", "1")
    monkeypatch.setenv("MESSAGING_DAILY_BUDGET_MICROUNITS", "100000")
    monkeypatch.setenv("MESSAGING_CHANNEL_BUDGET_MICROUNITS", '{"sms":100000,"whatsapp":100000}')
    monkeypatch.setenv("MESSAGING_COOLDOWN_SECONDS", "1")
    response = client.post(
        f"/v1/projects/{project_id}/claims",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "requester_name": "Disposable Customer",
            "contact_phone": phone,
            "assistance_mode": "immediate",
        },
    )
    assert response.status_code == 201, response.text
    claim = UUID(response.json()["snapshot"]["claim"]["claim_id"])
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    # Each fixture has a unique tenant; age only its own prior test notifications
    # through a new destination allowance instead of clearing any database.
    body = LinkRequest(
        channel="sms",
        expected_claim_revision=1,
        reason="Customer requested access",
        consent_reference="test-consent",
    )
    with factory.begin() as sql:
        # Global test cooldown must not couple independent fixture tenants.
        config = MessagingSettings()
        config.messaging_cooldown_seconds = 1
        result = NotificationService(sql, project_id, identity[0], config).create(
            claim, body, uuid4().hex
        )
    with factory() as sql:
        row = sql.get(NotificationRow, UUID(result["notification"]["notification_id"]))
        token = decrypt(config, row.ciphertext, row.key_id)
        grant_id, notification_id = row.grant_id, row.id
    return dict(
        client=client,
        project=UUID(str(project_id)),
        actor=identity[0],
        claim=claim,
        factory=factory,
        token=token,
        grant=grant_id,
        notification=notification_id,
        settings=config,
    )


def test_mock_fixture_has_no_operator_provider_authority(delivery):
    settings = delivery["settings"]
    assert not settings.messaging_enabled
    assert not settings.twilio_account_sid
    assert not settings.twilio_auth_token
    assert not settings.twilio_api_key_sid
    assert not settings.twilio_api_key_secret


def login(d):
    response = d["client"].post(
        "/v1/customer/access/exchange", json={"token": d["token"]}, headers={"Origin": ORIGIN}
    )
    assert response.status_code == 200, response.text
    return {
        "Origin": ORIGIN,
        "X-CSRF-Token": d["client"].cookies.get("xymphony_claim_csrf"),
        "X-Claim-Context": str(d["claim"]),
        "Idempotency-Key": uuid4().hex,
    }


def claim_job(d):
    ledger = JobLedger(d["factory"])
    job = ledger.claim(uuid4(), kinds=("claim_notification",), project_id=d["project"])
    assert job is not None
    return job


class FakeMessaging:
    def __init__(self, failure=None):
        self.messages = []
        self.failure = failure
        self.sid = "SM" + uuid4().hex

    async def send(self, message: Message):
        self.messages.append(message)
        if self.failure:
            raise self.failure
        return Accepted(self.sid)

    async def lookup(self, message_id):
        return "delivered"

    def verify_callback(self, signature, parameters, correlation_id):
        raise AppError(
            code="test_callback_unavailable", message="Use signed callback fixture", status_code=401
        )


def test_customer_exchange_projection_csrf_edit_attest_and_staff_denial(delivery):
    d = delivery
    headers = login(d)
    client = d["client"]
    replay = client.post(
        "/v1/customer/access/exchange", json={"token": d["token"]}, headers={"Origin": ORIGIN}
    )
    assert replay.status_code == 401
    current = client.get("/v1/customer/claim").json()
    assert current["watermark"] >= 1
    assert "organization_id" not in current["claim"] and "project_id" not in current["claim"]
    assert "confirmation" not in current["form"]["fields"]["claimantName"]
    body = dict(
        action="corrected", value="Oak Street", expected_form_revision=1, expected_field_revision=1
    )
    path = "/v1/customer/claim/form/fields/incidentLocation"
    assert (
        client.patch(
            path, json=body, headers={"Origin": ORIGIN, "Idempotency-Key": uuid4().hex}
        ).status_code
        == 403
    )
    assert (
        client.patch(
            path, json=body, headers={**headers, "Origin": "https://attacker.invalid"}
        ).status_code
        == 403
    )
    edited = client.patch(path, json=body, headers=headers)
    assert edited.status_code == 200, edited.text
    assert client.patch(path, json=body, headers=headers).json() == edited.json()
    assert (
        client.get("/v1/customer/claim").json()["form"]["fields"]["incidentLocation"]["value"]
        == "Oak Street"
    )
    stale = client.patch(path, json=body, headers={**headers, "Idempotency-Key": uuid4().hex})
    assert stale.status_code == 409
    assert "organization_id" not in stale.json()["details"]["snapshot"]["claim"]
    assert (
        client.patch(
            "/v1/customer/claim/form/fields/policyNumber", json=body, headers=headers
        ).status_code
        == 403
    )
    attested = client.post(
        "/v1/customer/claim/attestations",
        headers={**headers, "Idempotency-Key": uuid4().hex},
        json={
            "field_id": "incidentLocation",
            "text_version": "customer-accuracy-v1",
            "expected_form_revision": 2,
            "expected_field_revision": 2,
        },
    )
    assert attested.status_code == 200, attested.text
    assert (
        attested.json()["form"]["fields"]["incidentLocation"]["status"] == "awaiting_confirmation"
    )
    client.headers["Authorization"] = ""
    for suffix in ["", "/calls", "/operations", "/events"]:
        assert (
            client.get(f"/v1/projects/{d['project']}/claims/{d['claim']}{suffix}").status_code
            == 401
        )
    assert client.get("/v1/customer/claim?claim_id=" + str(uuid4())).json()["claim"][
        "claim_id"
    ] == str(d["claim"])
    assert client.post("/v1/customer/access/logout", headers=headers).status_code == 204
    assert client.get("/v1/customer/claim").status_code == 401


@pytest.mark.parametrize("failure", ["expired", "revoked", "unknown"])
def test_invalid_exchange_is_generic(delivery, failure):
    d = delivery
    with d["factory"].begin() as sql:
        grant = sql.get(AccessGrantRow, d["grant"])
        if failure == "expired":
            grant.expires_at = utcnow() - timedelta(seconds=1)
        if failure == "revoked":
            grant.revoked_at = utcnow()
    response = d["client"].post(
        "/v1/customer/access/exchange",
        json={"token": d["token"] if failure != "unknown" else "z" * 43},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 401 and response.json()["code"] == "customer_access_invalid"


def test_concurrent_exchange_and_session_expiry(delivery):
    d = delivery

    def attempt():
        try:
            with d["factory"].begin() as sql:
                return exchange(sql, d["token"], AccessSettings())[0]
        except AppError:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: attempt(), range(2)))
    assert len([r for r in results if r]) == 1
    secret = next(r for r in results if r)
    with d["factory"].begin() as sql:
        session = authenticate(sql, secret)
        session.expires_at = utcnow() - timedelta(seconds=1)
    with d["factory"]() as sql, pytest.raises(AppError):
        authenticate(sql, secret)


def test_events_atomic_replay_expiry_and_attestation_invalidation(delivery):
    d = delivery
    headers = login(d)
    with d["factory"]() as sql:
        before = watermark(sql, d["claim"])
    with pytest.raises(RuntimeError), d["factory"].begin() as sql:
        ClaimService(sql, d["project"], d["actor"]).mutate_field(
            d["claim"],
            "incidentLocation",
            FieldUpdate(
                action="corrected",
                value="Rolled back",
                expected_form_revision=1,
                expected_field_revision=1,
            ),
            uuid4().hex,
            "corrected",
        )
        raise RuntimeError("rollback")
    with d["factory"]() as sql:
        assert watermark(sql, d["claim"]) == before
        reset, events = read_events(sql, d["claim"], 0)
        assert not reset and events
        assert all("value" not in str(e) and "Disposable" not in str(e) for e in events)
    with d["factory"].begin() as sql:
        secret = d["client"].cookies.get("xymphony_claim_session")
        service = CustomerClaimService(sql, secret)
        service.mutate(
            "claimantName",
            __import__("xymphony_api.claims.contracts", fromlist=["FieldMutation"]).FieldMutation(
                expected_form_revision=1, expected_field_revision=1
            ),
            uuid4().hex,
            "attested",
        )
    d["client"].patch(
        "/v1/customer/claim/form/fields/claimantName",
        headers=headers,
        json=dict(
            action="corrected",
            value="Corrected Customer",
            expected_form_revision=1,
            expected_field_revision=1,
        ),
    )
    with d["factory"].begin() as sql:
        assert sql.scalar(
            select(CustomerAttestationRow.invalidated_at).where(
                CustomerAttestationRow.claim_id == d["claim"]
            )
        )
        sql.execute(
            delete(ClaimEventRow).where(
                ClaimEventRow.claim_id == d["claim"],
                ClaimEventRow.sequence < watermark(sql, d["claim"]),
            )
        )
        assert read_events(sql, d["claim"], 0)[0]


@pytest.mark.parametrize("channel", ["sms", "whatsapp"])
@pytest.mark.asyncio
async def test_mock_delivery_and_callback_order(delivery, channel):
    d = delivery
    with d["factory"].begin() as sql:
        sql.get(NotificationRow, d["notification"]).channel = channel
    provider = FakeMessaging()
    job = claim_job(d)
    await execute_notification(d["factory"], job, provider, d["settings"])
    assert len(provider.messages) == 1
    with d["factory"].begin() as sql:
        row = sql.get(NotificationRow, d["notification"])
        assert row.state == "accepted" and row.ciphertext is None
        attempt = sql.scalar(
            select(NotificationAttemptRow).where(NotificationAttemptRow.notification_id == row.id)
        )
        for state in ["delivered", "sent", "delivered"]:
            callback(sql, attempt.id, {"MessageSid": provider.sid, "MessageStatus": state}, "mock")
        assert row.state == "delivered"
        assert (
            sql.scalar(
                select(func.count())
                .select_from(NotificationEventRow)
                .where(NotificationEventRow.attempt_id == attempt.id)
            )
            == 2
        )
    assert d["token"] in provider.messages[0].url
    assert provider.messages[0].channel == channel


@pytest.mark.asyncio
async def test_uncertain_and_duplicate_jobs_never_resend(delivery):
    d = delivery
    provider = FakeMessaging(SendFailure("test_timeout", uncertain=True))
    job = claim_job(d)
    await execute_notification(d["factory"], job, provider, d["settings"])
    # Reclaim the scheduled monitor, simulating restart; no external second send.
    with d["factory"].begin() as sql:
        sql.get(JobRow, job.id).available_at = utcnow() - timedelta(seconds=1)
    again = claim_job(d)
    await execute_notification(d["factory"], again, provider, d["settings"])
    assert len(provider.messages) == 1
    with d["factory"]() as sql:
        row = sql.get(NotificationRow, d["notification"])
        assert row.state == "uncertain" and row.ciphertext is None
        assert d["token"] not in str(sql.get(JobRow, job.id).payload)


@pytest.mark.asyncio
async def test_revoked_queued_link_not_sent(delivery):
    d = delivery
    base = f"/v1/projects/{d['project']}/claims/{d['claim']}"
    response = d["client"].post(
        base + f"/access-links/{d['grant']}/revoke",
        headers={"Idempotency-Key": uuid4().hex},
        json={"reason": "Access withdrawn"},
    )
    assert response.status_code == 200
    provider = FakeMessaging()
    await execute_notification(d["factory"], claim_job(d), provider, d["settings"])
    assert not provider.messages


def revoke_staff_authority(d):
    with d["factory"].begin() as sql:
        project = sql.get(ProjectRow, d["project"])
        assert project is not None
        sql.execute(
            delete(MembershipRow).where(
                MembershipRow.organization_id == project.organization_id,
                MembershipRow.user_id == d["actor"],
            )
        )


@pytest.mark.asyncio
async def test_delivered_callback_survives_authority_revocation_and_monitor(delivery):
    d = delivery
    provider = FakeMessaging()
    job = claim_job(d)
    await execute_notification(d["factory"], job, provider, d["settings"])
    with d["factory"].begin() as sql:
        row = sql.get(NotificationRow, d["notification"])
        attempt = sql.scalar(
            select(NotificationAttemptRow).where(
                NotificationAttemptRow.notification_id == d["notification"]
            )
        )
        callback(
            sql,
            attempt.id,
            {"MessageSid": provider.sid, "MessageStatus": "delivered"},
            "mock",
        )
        row_id, attempt_id = row.id, attempt.id
        sql.get(JobRow, job.id).available_at = utcnow() - timedelta(seconds=1)
    revoke_staff_authority(d)
    monitor = claim_job(d)
    await execute_notification(d["factory"], monitor, provider, d["settings"])
    assert len(provider.messages) == 1
    with d["factory"]() as sql:
        row = sql.get(NotificationRow, row_id)
        attempt = sql.get(NotificationAttemptRow, attempt_id)
        assert row.state == "delivered" and row.error_code is None
        assert attempt.state == "delivered" and attempt.provider_id == provider.sid


@pytest.mark.asyncio
async def test_revoked_staff_cannot_start_queued_notification(delivery):
    d = delivery
    revoke_staff_authority(d)
    provider = FakeMessaging()
    await execute_notification(d["factory"], claim_job(d), provider, d["settings"])
    assert provider.messages == []
    with d["factory"]() as sql:
        row = sql.get(NotificationRow, d["notification"])
        assert row.state == "failed"
        assert row.error_code == "messaging_authority_revoked"
        assert row.ciphertext is None


def test_customer_snapshot_reads_are_rate_limited_per_session_and_recover(delivery, monkeypatch):
    from fastapi.testclient import TestClient

    d = delivery
    login(d)
    monkeypatch.setenv("CUSTOMER_REQUESTS_PER_MINUTE", "1")
    monkeypatch.setenv("CUSTOMER_IP_REQUESTS_PER_MINUTE", "20")
    with TestClient(d["client"].app, client=("192.0.2.81", 123)) as isolated_client:
        isolated_client.cookies.update(d["client"].cookies)
        assert isolated_client.get("/v1/customer/claim").status_code == 200
        limited = isolated_client.get("/v1/customer/claim")
        assert limited.status_code == 429
        with d["factory"].begin() as sql:
            session = authenticate(sql, isolated_client.cookies.get("xymphony_claim_session"))
            bucket = secret_digest("customer-read-principal:" + str(session.id))
            sql.execute(
                update(CustomerRateRow)
                .where(CustomerRateRow.bucket == bucket)
                .values(window=utcnow() - timedelta(minutes=1))
            )
        assert isolated_client.get("/v1/customer/claim").status_code == 200
        isolated_client.cookies.clear()
        assert isolated_client.get("/v1/customer/claim").status_code == 401


def test_signature_and_encryption_fail_closed(delivery, monkeypatch):
    d = delivery
    settings = d["settings"].model_copy(
        update=dict(
            messaging_enabled=False,
            twilio_account_sid=__import__("pydantic").SecretStr("ACtest"),
            twilio_api_key_sid=__import__("pydantic").SecretStr("SKtest"),
            twilio_api_key_secret=__import__("pydantic").SecretStr("secret"),
            twilio_auth_token=__import__("pydantic").SecretStr("callback-key"),
            messaging_callback_url="https://callback.example/v1/webhooks/messaging/twilio",
        )
    )
    attempt = str(uuid4())
    params = {"AccountSid": "ACtest", "MessageSid": "SMtest", "MessageStatus": "delivered"}
    material = (
        settings.messaging_callback_url
        + "?attempt="
        + attempt
        + "".join(k + params[k] for k in sorted(params))
    )
    signature = base64.b64encode(
        hmac.new(b"callback-key", material.encode(), hashlib.sha1).digest()
    ).decode()
    verify_twilio(settings, signature, params, attempt)
    with pytest.raises(AppError):
        verify_twilio(settings, "forged", params, attempt)
    with pytest.raises(AppError) as missing_callback_config:
        verify_twilio(MessagingSettings(_env_file=None), signature, params, attempt)
    assert missing_callback_config.value.status_code == 503
    with pytest.raises(AppError):
        MessagingSettings().model_copy(update={"messaging_keys": {}}).cipher()
    with pytest.raises(AppError):
        MessagingSettings().model_copy(
            update={"messaging_keys": {"v1": __import__("pydantic").SecretStr("bad")}}
        ).cipher()
    with d["factory"]() as sql:
        grant = sql.get(AccessGrantRow, d["grant"])
        assert grant.token_hash == secret_digest(d["token"]) and len(d["token"]) >= 43


@pytest.mark.asyncio
async def test_sse_releases_connections_and_terminates_on_revocation(delivery):
    d = delivery
    login(d)
    secret = d["client"].cookies.get("xymphony_claim_session")
    settings = AccessSettings(claim_stream_poll_seconds=0.1)
    connection = reserve(d["factory"], settings, d["claim"], d["project"], None, secret)
    iterator = stream(
        d["factory"], settings, connection, d["claim"], d["project"], 0, secret=secret
    )
    first = await anext(iterator)
    assert "event: claim" in first
    # If the stream retained its transaction/locks, this independent revoke would block.
    with d["factory"].begin() as sql:
        sql.get(AccessGrantRow, d["grant"]).revoked_at = utcnow()
    for _ in range(3):
        if "access-expired" in await anext(iterator):
            break
    else:
        pytest.fail("Revocation was not enforced")
    await iterator.aclose()


def test_rotation_revokes_sessions_and_old_link(delivery):
    d = delivery
    login(d)
    with d["factory"].begin() as sql:
        sql.get(NotificationRow, d["notification"]).created_at = utcnow() - timedelta(seconds=2)
    base = f"/v1/projects/{d['project']}/claims/{d['claim']}"
    key = uuid4().hex
    body = dict(
        channel="whatsapp",
        expected_claim_revision=1,
        reason="Requested replacement",
        consent_reference="renewal-consent",
    )
    result = d["client"].post(
        base + f"/access-links/{d['grant']}/resend", headers={"Idempotency-Key": key}, json=body
    )
    assert result.status_code == 201, result.text
    assert result.json()["generation"] == 2
    duplicate_rotation = d["client"].post(
        base + f"/access-links/{d['grant']}/resend",
        headers={"Idempotency-Key": uuid4().hex},
        json=body,
    )
    assert duplicate_rotation.status_code == 409
    assert duplicate_rotation.json()["code"] == "claim_grant_superseded"
    assert d["client"].get("/v1/customer/claim").status_code == 401
    assert (
        d["client"]
        .post(
            base + f"/access-links/{d['grant']}/resend", headers={"Idempotency-Key": key}, json=body
        )
        .status_code
        == 201
    )
    with d["factory"]() as sql:
        assert sql.get(NotificationRow, d["notification"]).ciphertext is None
        assert sql.get(AccessGrantRow, d["grant"]).revoked_at
        assert (
            sql.scalar(
                select(func.count())
                .select_from(AccessGrantRow)
                .where(AccessGrantRow.claim_id == d["claim"])
            )
            == 2
        )


def test_link_creation_idempotency_replays_after_claim_revision_changes(delivery):
    d = delivery
    with d["factory"].begin() as sql:
        sql.get(NotificationRow, d["notification"]).created_at = utcnow() - timedelta(seconds=2)
    base = f"/v1/projects/{d['project']}/claims/{d['claim']}"
    body = dict(
        channel="sms",
        expected_claim_revision=1,
        reason="Customer requested access",
        consent_reference="idempotency-test",
    )
    key = uuid4().hex
    first = d["client"].post(base + "/access-links", headers={"Idempotency-Key": key}, json=body)
    assert first.status_code == 201, first.text
    original_grant = first.json()["grant_id"]
    with d["factory"].begin() as sql:
        snapshot = ClaimService(sql, d["project"], d["actor"]).get(d["claim"])
        ClaimService(sql, d["project"], d["actor"]).mutate_field(
            d["claim"],
            "incidentLocation",
            FieldUpdate(
                action="corrected",
                value="Concurrent claim edit",
                expected_form_revision=snapshot.form.form_revision,
                expected_field_revision=snapshot.form.fields["incidentLocation"].revision,
            ),
            uuid4().hex,
            "corrected",
        )
    replay = d["client"].post(base + "/access-links", headers={"Idempotency-Key": key}, json=body)
    assert replay.status_code == 201 and replay.json()["grant_id"] == original_grant
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(AccessGrantRow)
                .where(AccessGrantRow.claim_id == d["claim"])
            )
            == 2
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(NotificationRow)
                .where(NotificationRow.claim_id == d["claim"])
            )
            == 2
        )
    with d["factory"].begin() as sql:
        latest = sql.scalar(
            select(NotificationRow)
            .where(NotificationRow.claim_id == d["claim"])
            .order_by(NotificationRow.created_at.desc())
            .limit(1)
        )
        latest.created_at = utcnow() - timedelta(seconds=2)
    changed = {**body, "expected_claim_revision": 2}
    new_key = uuid4().hex
    new_operation = d["client"].post(
        base + "/access-links", headers={"Idempotency-Key": new_key}, json=changed
    )
    assert new_operation.status_code == 201
    assert new_operation.json()["grant_id"] != original_grant


@pytest.mark.parametrize(
    "policy", ["destination", "country", "channel", "budget", "cooldown", "key"]
)
def test_delivery_policy_rejects_before_persisting(delivery, policy):
    d = delivery
    config = d["settings"].model_copy(deep=True)
    if policy == "destination":
        config.messaging_destinations = {}
    if policy == "country":
        config.messaging_allowed_countries = []
    if policy == "channel":
        config.messaging_channels = []
    if policy == "budget":
        config.messaging_daily_budget_microunits = 0
    if policy == "key":
        config.messaging_keys = {}
    with pytest.raises(AppError), d["factory"].begin() as sql:
        NotificationService(sql, d["project"], d["actor"], config).create(
            d["claim"],
            LinkRequest(
                channel="sms",
                expected_claim_revision=1,
                reason="Policy check",
                consent_reference="check",
            ),
            uuid4().hex,
        )
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(NotificationRow)
                .where(NotificationRow.claim_id == d["claim"])
            )
            == 1
        )


@pytest.mark.asyncio
async def test_retry_only_after_known_rejection(delivery):
    d = delivery
    provider = FakeMessaging(SendFailure("messaging_throttled", retryable=True))
    job = claim_job(d)
    await execute_notification(d["factory"], job, provider, d["settings"])
    with d["factory"].begin() as sql:
        assert sql.get(NotificationRow, d["notification"]).ciphertext
        sql.get(JobRow, job.id).available_at = utcnow() - timedelta(seconds=1)
    provider.failure = None
    await execute_notification(d["factory"], claim_job(d), provider, d["settings"])
    assert len(provider.messages) == 2
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(NotificationAttemptRow)
                .where(NotificationAttemptRow.notification_id == d["notification"])
            )
            == 2
        )


@pytest.mark.asyncio
async def test_callback_before_send_response_and_lost_lease(delivery):
    d = delivery

    class CallbackFirst(FakeMessaging):
        async def send(self, message):
            with d["factory"].begin() as sql:
                callback(
                    sql,
                    UUID(message.correlation_id),
                    {"MessageSid": self.sid, "MessageStatus": "delivered"},
                    "mock",
                )
            return Accepted(self.sid)

    job = claim_job(d)
    await execute_notification(d["factory"], job, CallbackFirst(), d["settings"])
    with d["factory"]() as sql:
        assert sql.get(NotificationRow, d["notification"]).state == "delivered"
    with pytest.raises(RuntimeError):
        await execute_notification(d["factory"], job, FakeMessaging(), d["settings"])


def test_customer_scope_and_stream_limits(delivery):
    d = delivery
    login(d)
    secret = d["client"].cookies.get("xymphony_claim_session")
    with d["factory"]() as sql, pytest.raises(AppError):
        CustomerClaimService(sql, secret).get(uuid4())
    with pytest.raises(AppError):
        reserve(d["factory"], AccessSettings(), uuid4(), d["project"], None, secret)
    settings = AccessSettings(claim_stream_connections=1)
    reserve(d["factory"], settings, d["claim"], d["project"], None, secret)
    with pytest.raises(AppError) as exc:
        reserve(d["factory"], settings, d["claim"], d["project"], None, secret)
    assert exc.value.status_code == 429


def test_concurrent_sequences_and_watermark(delivery):
    d = delivery

    def change(index):
        with d["factory"].begin() as sql:
            service = ClaimService(sql, d["project"], d["actor"])
            service.repo.authorize(write=True)
            snap = service.get(d["claim"])
            service.mutate_field(
                d["claim"],
                "incidentLocation",
                FieldUpdate(
                    action="corrected",
                    value="Concurrent location " + str(index),
                    expected_form_revision=snap.form.form_revision,
                    expected_field_revision=snap.form.fields["incidentLocation"].revision,
                ),
                uuid4().hex,
                "corrected",
            )

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(change, range(4)))
    with d["factory"]() as sql:
        events = sql.scalars(
            select(ClaimEventRow.sequence)
            .where(ClaimEventRow.claim_id == d["claim"])
            .order_by(ClaimEventRow.sequence)
        ).all()
        assert list(events) == list(range(1, 6))
        assert watermark(sql, d["claim"]) == 5


def test_rate_limit_commits_failed_attempts(delivery, monkeypatch):
    d = delivery
    monkeypatch.setenv("CUSTOMER_REQUESTS_PER_MINUTE", "2")
    monkeypatch.setenv("CUSTOMER_IP_REQUESTS_PER_MINUTE", "2")
    # A new client source separates this test from previous exchange admissions.
    from fastapi.testclient import TestClient

    unknown_token = uuid4().hex + uuid4().hex
    with TestClient(d["client"].app, client=("192.0.2.55", 123)) as client:
        responses = [
            client.post(
                "/v1/customer/access/exchange",
                headers={"Origin": ORIGIN},
                json={"token": unknown_token},
            )
            for _ in range(3)
        ]
        assert [r.status_code for r in responses] == [401, 401, 429]


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["sms", "whatsapp"])
@pytest.mark.parametrize(
    "status,expected",
    [(201, "accepted"), (429, "retry"), (500, "uncertain"), (400, "rejected"), (None, "uncertain")],
)
async def test_twilio_adapter_without_network(delivery, monkeypatch, status, expected, channel):
    import httpx
    from pydantic import SecretStr

    d = delivery
    settings = d["settings"].model_copy(
        update=dict(
            messaging_enabled=True,
            twilio_account_sid=SecretStr("ACtest"),
            twilio_api_key_sid=SecretStr("SKtest"),
            twilio_api_key_secret=SecretStr("secret"),
            twilio_auth_token=SecretStr("token"),
            messaging_callback_url="https://callback.example/status",
            twilio_sms_sender="+14155550100",
            twilio_whatsapp_sender="whatsapp:+14155550100",
            twilio_whatsapp_content_sid="HXtest",
        )
    )
    original = httpx.AsyncClient
    seen = []

    def handler(request):
        seen.append(request.content.decode())
        if status is None:
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        return httpx.Response(status, json={"sid": "SMtest"})

    monkeypatch.setattr(
        "xymphony_api.claims.messaging.httpx.AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    adapter = TwilioMessaging(settings)
    message = Message(
        "+14155550128",
        channel,
        "https://claims.example/claims/access#token=disposable",
        str(uuid4()),
    )
    if expected == "accepted":
        assert (await adapter.send(message)).state == "accepted"
        if channel == "sms":
            assert "Body=" in seen[0]
        else:
            assert "ContentSid=HXtest" in seen[0] and "ContentVariables=" in seen[0]
            assert "Body=" not in seen[0]
    else:
        with pytest.raises(SendFailure) as exc:
            await adapter.send(message)
        assert exc.value.uncertain == (expected == "uncertain")
        assert exc.value.retryable == (expected == "retry")


def test_exchange_replaces_browser_identity_and_rejects_old_tab_writes(delivery):
    from xymphony_api.claims.contracts import Registration

    d = delivery
    headers = login(d)
    old_secret = d["client"].cookies.get("xymphony_claim_session")
    with d["factory"].begin() as sql:
        # A second claim uses a distinct approved fixture destination.
        other_phone = "+1416" + str(uuid4().int % 10000000).zfill(7)
        settings = d["settings"].model_copy(deep=True)
        settings.messaging_destinations[other_phone] = "US"
        result = ClaimService(sql, d["project"], d["actor"]).register(
            Registration(
                requester_name="Other disposable claimant",
                contact_phone=other_phone,
                assistance_mode="immediate",
            ),
            uuid4().hex,
        )
        receipt = NotificationService(sql, d["project"], d["actor"], settings).create(
            result.snapshot.claim.claim_id,
            LinkRequest(
                channel="sms",
                expected_claim_revision=1,
                reason="Other claim access",
                consent_reference="fixture",
            ),
            uuid4().hex,
        )
        row = sql.get(NotificationRow, UUID(receipt["notification"]["notification_id"]))
        token = decrypt(settings, row.ciphertext, row.key_id)
    assert (
        d["client"]
        .post("/v1/customer/access/exchange", headers={"Origin": ORIGIN}, json={"token": token})
        .status_code
        == 200
    )
    with d["factory"]() as sql, pytest.raises(AppError):
        authenticate(sql, old_secret)
    headers["X-CSRF-Token"] = d["client"].cookies.get("xymphony_claim_csrf")
    response = d["client"].patch(
        "/v1/customer/claim/form/fields/incidentLocation",
        headers=headers,
        json=dict(
            action="corrected",
            value="Old tab must not write this",
            expected_form_revision=1,
            expected_field_revision=1,
        ),
    )
    assert response.status_code == 409 and response.json()["code"] == "claim_context_changed"
    assert "snapshot" not in response.json().get("details", {})


@pytest.mark.asyncio
async def test_revocation_during_send_preserves_actual_delivery_evidence(delivery):
    from xymphony_api.claims.notifications import Revoke

    d = delivery

    class RevokeDuringSend(FakeMessaging):
        async def send(self, message):
            with d["factory"].begin() as sql:
                NotificationService(sql, d["project"], d["actor"]).revoke(
                    d["claim"], d["grant"], Revoke(reason="Race acceptance"), uuid4().hex
                )
                callback(
                    sql,
                    UUID(message.correlation_id),
                    {"MessageSid": self.sid, "MessageStatus": "delivered"},
                    "mock",
                )
            return Accepted(self.sid)

    await execute_notification(d["factory"], claim_job(d), RevokeDuringSend(), d["settings"])
    with d["factory"]() as sql:
        assert sql.get(NotificationRow, d["notification"]).state == "delivered"
        assert sql.get(AccessGrantRow, d["grant"]).revoked_at
        with pytest.raises(AppError):
            exchange(sql, d["token"], AccessSettings())


@pytest.mark.asyncio
async def test_monitor_deadline_does_not_recreate_jobs_forever(delivery):
    from xymphony_api.claims.notification_jobs import recover_notifications

    d = delivery
    provider = FakeMessaging(SendFailure("timeout", uncertain=True))
    job = claim_job(d)
    await execute_notification(d["factory"], job, provider, d["settings"])
    with d["factory"].begin() as sql:
        sql.get(JobRow, job.id).available_at = utcnow() - timedelta(seconds=1)
        attempt = sql.scalar(
            select(NotificationAttemptRow).where(
                NotificationAttemptRow.notification_id == d["notification"]
            )
        )
        attempt.intent_at = utcnow() - timedelta(days=1)
    await execute_notification(d["factory"], claim_job(d), provider, d["settings"])
    recover_notifications(d["factory"])
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(JobRow)
                .where(JobRow.payload["notification_id"].astext == str(d["notification"]))
            )
            == 1
        )
        assert (
            sql.get(NotificationRow, d["notification"]).error_code
            == "messaging_delivery_unverified"
        )


def test_new_api_instance_replays_committed_events(delivery, monkeypatch):
    from fastapi.testclient import TestClient

    from xymphony_api.main import create_app

    d = delivery
    login(d)
    snapshot = d["client"].get("/v1/customer/claim").json()
    with d["factory"].begin() as sql:
        ClaimService(sql, d["project"], d["actor"]).mutate_field(
            d["claim"],
            "incidentLocation",
            FieldUpdate(
                action="corrected",
                value="Persisted across API instance",
                expected_form_revision=1,
                expected_field_revision=1,
            ),
            uuid4().hex,
            "corrected",
        )
    monkeypatch.setenv("CLAIM_STREAM_SECONDS", "1")
    monkeypatch.setenv("CLAIM_STREAM_POLL_SECONDS", "0.1")
    with TestClient(create_app()) as restarted:
        restarted.cookies.update(d["client"].cookies)
        restored = restarted.get("/v1/customer/claim")
        assert restored.status_code == 200
        assert (
            restored.json()["form"]["fields"]["incidentLocation"]["value"]
            == "Persisted across API instance"
        )
        events = restarted.get(
            "/v1/customer/claim/events", headers={"Last-Event-ID": str(snapshot["watermark"])}
        )
        assert events.status_code == 200 and "event: claim" in events.text
        assert "Persisted across API instance" not in events.text


def test_ordinary_responses_and_logs_do_not_expose_delivery_secrets(delivery, caplog):
    d = delivery
    with d["factory"]() as sql:
        ciphertext = sql.get(NotificationRow, d["notification"]).ciphertext
        job = sql.scalar(
            select(JobRow).where(JobRow.payload["notification_id"].astext == str(d["notification"]))
        )
        job_id = job.id
    with caplog.at_level("INFO"):
        for suffix in ["/access-links", "/notifications"]:
            response = d["client"].get(f"/v1/projects/{d['project']}/claims/{d['claim']}" + suffix)
            assert (
                response.status_code == 200
                and d["token"] not in response.text
                and ciphertext not in response.text
            )
        response = d["client"].get(f"/v1/projects/{d['project']}/jobs/{job_id}")
        assert "payload" not in response.json()
        login(d)
    assert d["token"] not in caplog.text and ciphertext not in caplog.text


@pytest.mark.asyncio
async def test_signed_callback_http_and_account_binding(delivery, monkeypatch):
    from pydantic import SecretStr

    d = delivery
    for name, value in dict(
        MESSAGING_ENABLED="true",
        TWILIO_ACCOUNT_SID="ACfixture",
        TWILIO_API_KEY_SID="SKfixture",
        TWILIO_API_KEY_SECRET="fixture-send",
        TWILIO_AUTH_TOKEN="fixture-callback",
        MESSAGING_CALLBACK_URL="https://callback.example/v1/webhooks/messaging/twilio",
    ).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("MESSAGING_ENABLED", "false")
    config = d["settings"].model_copy(update={"twilio_account_sid": SecretStr("ACfixture")})
    provider = FakeMessaging()
    await execute_notification(d["factory"], claim_job(d), provider, config)
    with d["factory"]() as sql:
        attempt = sql.scalar(
            select(NotificationAttemptRow).where(
                NotificationAttemptRow.notification_id == d["notification"]
            )
        )
        attempt_id = str(attempt.id)
    params = {"AccountSid": "ACfixture", "MessageSid": provider.sid, "MessageStatus": "delivered"}
    canonical = "https://callback.example/v1/webhooks/messaging/twilio?attempt=" + attempt_id
    material = canonical + "".join(k + params[k] for k in sorted(params))
    signature = base64.b64encode(
        hmac.new(b"fixture-callback", material.encode(), hashlib.sha1).digest()
    ).decode()
    path = "/v1/webhooks/messaging/twilio?attempt=" + attempt_id
    assert (
        d["client"].post(path, data=params, headers={"X-Twilio-Signature": "forged"}).status_code
        == 401
    )
    for _ in range(2):
        assert (
            d["client"]
            .post(path, data=params, headers={"X-Twilio-Signature": signature})
            .status_code
            == 204
        )
    assert (
        d["client"]
        .post(path + "&unexpected=1", data=params, headers={"X-Twilio-Signature": signature})
        .status_code
        == 422
    )
    with d["factory"]() as sql:
        assert sql.get(NotificationRow, d["notification"]).state == "delivered"
        assert (
            sql.scalar(
                select(func.count())
                .select_from(NotificationEventRow)
                .where(NotificationEventRow.attempt_id == UUID(attempt_id))
            )
            == 1
        )


@pytest.mark.parametrize("cookie_present", [False, True])
@pytest.mark.parametrize("valid_origin", [False, True])
def test_resume_rejection_correlates_request_without_exposing_credentials(
    delivery, caplog, cookie_present, valid_origin
):
    import logging

    from sqlalchemy import func, select

    from xymphony_api.models import SessionRow

    d = delivery
    request_id = str(uuid4())
    headers = {"X-Request-ID": request_id, "X-Claim-Context": str(d["claim"])}
    if valid_origin:
        headers["Origin"] = ORIGIN
    invalid_secret = "synthetic-invalid-session-do-not-log"
    if cookie_present:
        headers["Cookie"] = "xymphony_claim_session=" + invalid_secret
    with d["factory"]() as sql:
        before = sql.scalar(
            select(func.count())
            .select_from(SessionRow)
            .where(SessionRow.project_id == d["project"])
        )
    with caplog.at_level(logging.WARNING):
        response = d["client"].post(
            "/v1/customer/claim/voice-token",
            json={"connection_id": str(uuid4())},
            headers=headers,
        )
    assert response.status_code == (401 if valid_origin else 403)
    assert response.json()["code"] == (
        "customer_access_invalid" if valid_origin else "customer_origin_invalid"
    )
    assert response.json()["request_id"] == request_id
    assert response.headers["x-request-id"] == request_id
    record = next(
        record for record in caplog.records
        if record.getMessage() == "app_error" and getattr(record, "request_id", None) == request_id
    )
    assert record.route_template == "/v1/customer/claim/voice-token"
    assert record.method == "POST" and record.customer_cookie_present is cookie_present
    assert invalid_secret not in caplog.text
    with d["factory"]() as sql:
        assert sql.scalar(
            select(func.count())
            .select_from(SessionRow)
            .where(SessionRow.project_id == d["project"])
        ) == before
