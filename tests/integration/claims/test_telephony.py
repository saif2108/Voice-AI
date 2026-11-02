"""Offline M3 acceptance: isolated PostgreSQL, mocked SIP, no carrier calls."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from livekit import api
from pydantic import ValidationError
from sqlalchemy import select
from tests.integration.claims.test_runtime import bound  # noqa: F401

from xymphony_api.claims.models import ClaimSessionRow
from xymphony_api.errors import AppError, ConflictError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import MembershipRow, SessionRow
from xymphony_api.telephony.config import TelephonySettings
from xymphony_api.telephony.contracts import CallAction, CallCreate, CallReschedule, transition
from xymphony_api.telephony.events import accept_event
from xymphony_api.telephony.models import CallAttemptRow, CallEventRow, CallRequestRow
from xymphony_api.telephony.orchestration import CallOrchestrator
from xymphony_api.telephony.readiness import acknowledge_ready
from xymphony_api.telephony.service import CallService
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_realtime.telephony import CallObservation, DialFailure


@pytest.fixture
def calls(bound, test_settings):  # noqa: F811 -- imported shared pytest fixture
    factory, actor, project, claim, runtime, _ = bound
    config = TelephonySettings(
        _env_file=None,
        telephony_enabled=True,
        telephony_trunk_id="test-trunk",
        telephony_caller_id="+14155550129",
        telephony_destinations={"+14155550128": "US"},
        telephony_allowed_countries=["US"],
        telephony_calling_start_hour_utc=0,
        telephony_calling_end_hour_utc=24,
        telephony_call_reserve_microunits=100,
        telephony_daily_budget_microunits=10000,
    )
    base = test_settings.model_copy(
        update={
            "livekit_url": "wss://example.invalid",
            "livekit_api_key": "test-key",
            "livekit_api_secret": "test-signing-secret-32-characters-minimum",
        }
    )

    def service(sql):
        return CallService(sql, project, actor, config, base)

    with factory.begin() as sql:
        revision = service(sql).claims.get(claim).claim.revision
    body = CallCreate(
        agent_version_id=runtime.agent_version_id,
        expected_claim_revision=revision,
        consent_reference="test-consent",
        reason="Controlled test",
    )
    yield factory, service, body, claim, CallOrchestrator(factory, config, base)
    # Isolate global capacity tests while retaining every row for inspection.
    # Only this fixture's unique tenant is touched, never an existing/dev database.
    with factory.begin() as sql:
        for leg in sql.scalars(select(CallAttemptRow).where(CallAttemptRow.project_id == project)):
            if leg.state not in {"completed", "failed", "cancelled", "busy", "no_answer"}:
                leg.state = "cancelled"
        for row in sql.scalars(select(CallRequestRow).where(CallRequestRow.project_id == project)):
            if row.state not in {"completed", "failed", "cancelled", "busy", "no_answer"}:
                row.state = "cancelled"


def create(calls, **updates):
    factory, service, body, claim, _ = calls
    with factory.begin() as sql:
        return service(sql).create(claim, body.model_copy(update=updates), uuid4().hex)


def claim_job(calls):
    factory = calls[0]
    # Only make this test's requests due; do not consume jobs from other fixtures.
    with factory.begin() as sql:
        jobs = sql.scalars(
            select(JobRow).where(
                JobRow.kind == "claim_call",
                JobRow.project_id == calls[1](sql).project_id,
                JobRow.status == "queued",
            )
        ).all()
        for row in jobs:
            row.available_at = datetime.now(UTC) - timedelta(seconds=1)
    return JobLedger(factory).claim(
        uuid4(), kinds=("claim_call",), project_id=calls[1](sql).project_id
    )


def prepare_ready(calls, **updates):
    factory, _, _, _, runner = calls
    result = create(calls, **updates)
    job = claim_job(calls)
    assert runner.prepare(job) is None
    with factory.begin() as sql:
        attempt = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        coordinator = WorkerCoordinator(factory)
        runtime = sql.get(SessionRow, attempt.runtime_session_id)
        runtime.status = "active"
        runtime_id, room, org, project = (
            runtime.id,
            attempt.room,
            runtime.organization_id,
            runtime.project_id,
        )
    worker = coordinator.register(organization_id=org, project_id=project, identity="test-ready")
    assert coordinator.claim(worker, runtime_id)
    generation = coordinator.generation(worker, runtime_id)
    with factory.begin() as sql:
        acknowledge_ready(sql, runtime_id, worker, generation, room)
    return result, claim_job(calls)


class SIP:
    def __init__(self, failure=None, observed="connected"):
        self.dials, self.observations, self.terminations = 0, 0, 0
        self.failure, self.observed = failure, observed

    async def initiate_call(self, target):
        self.dials += 1
        if self.failure:
            raise self.failure
        return CallObservation("connected", "PA_test", "SIP_" + target.attempt_id)

    async def get_call_status(self, target):
        self.observations += 1
        return CallObservation(self.observed, "PA_test", "SIP_" + target.attempt_id)

    async def terminate_call(self, target):
        self.terminations += 1


def test_request_idempotency_concurrency_and_terminal_enforcement(calls):
    factory, service, body, claim, _ = calls
    key, barrier = uuid4().hex, Barrier(2)

    def write(_):
        barrier.wait(3)
        with factory.begin() as sql:
            return service(sql).create(claim, body, key).call_request_id

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(write, range(2)))
    assert ids[0] == ids[1]
    with factory.begin() as sql:
        store = service(sql)
        with pytest.raises(ConflictError, match="different input"):
            store.create(claim, body.model_copy(update={"reason": "different"}), key)
    with factory.begin() as sql:
        result = service(sql).cancel(
            claim, ids[0], CallAction(expected_revision=1, reason="Stop"), "cancel"
        )
        assert result.state == "cancelled"
    with factory.begin() as sql:
        with pytest.raises(ConflictError, match="ended"):
            service(sql).cancel(
                claim, ids[0], CallAction(expected_revision=2, reason="Again"), "again"
            )


def test_job_routing_scheduled_and_reschedule_generation(calls):
    future = datetime.now(UTC) + timedelta(hours=2)
    result = create(calls, scheduled_at=future, timezone="Asia/Riyadh")
    factory, service, _, claim, runner = calls
    assert JobLedger(factory).claim(uuid4()) is None
    with factory() as sql:
        assert (
            JobLedger(factory).claim(
                uuid4(), kinds=("claim_call",), project_id=service(sql).project_id
            )
            is None
        )
    with factory.begin() as sql:
        service(sql).reschedule(
            claim,
            result.call_request_id,
            CallReschedule(
                expected_revision=1,
                reason="Later",
                scheduled_at=future + timedelta(hours=1),
                timezone="Asia/Riyadh",
            ),
            "reschedule",
        )
    old = claim_job(calls)
    assert runner.prepare(old) is None
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).attempt_count == 0


@pytest.mark.parametrize("failure", ["no_worker", "stale", "wrong_room", "ended", "cancelled"])
def test_readiness_failures_never_dial(calls, failure):
    result = create(calls)
    factory, service, _, claim, runner = calls
    job = claim_job(calls)
    runner.prepare(job)
    with factory.begin() as sql:
        attempt = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        runtime = sql.get(SessionRow, attempt.runtime_session_id)
        if failure == "no_worker":
            attempt.created_at = datetime.now(UTC) - timedelta(minutes=3)
        elif failure == "cancelled":
            service(sql).cancel(
                claim,
                result.call_request_id,
                CallAction(expected_revision=2, reason="Stop"),
                "cancel",
            )
        else:
            coordinator = WorkerCoordinator(factory)
            worker = coordinator.register(
                organization_id=runtime.organization_id,
                project_id=runtime.project_id,
                identity="bad-ready",
            )
            assert coordinator.claim(worker, runtime.id)
            generation = coordinator.generation(worker, runtime.id)
            with pytest.raises((RuntimeError, AppError)):
                acknowledge_ready(
                    sql,
                    runtime.id,
                    worker,
                    generation + 1 if failure == "stale" else generation,
                    "wrong-room" if failure == "wrong_room" else attempt.room,
                )
    next_job = claim_job(calls)
    assert runner.prepare(next_job) is None
    with factory() as sql:
        assert (
            sql.scalar(
                select(CallAttemptRow.dispatch_intent_at).where(
                    CallAttemptRow.request_id == result.call_request_id
                )
            )
            is None
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "busy", "no_answer", "failed", "uncertain"])
async def test_mock_dispatch_outcomes_and_no_automatic_duplicate(calls, outcome):
    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    sip = SIP(None if outcome == "success" else DialFailure("test_failure", outcome))
    await runner.execute(job, sip)
    assert sip.dials == 1
    with factory() as sql:
        row = sql.get(CallRequestRow, result.call_request_id)
        assert row.state == ("connected" if outcome == "success" else outcome)
        assert row.attempt_count == 1
    if outcome in {"success", "uncertain"}:
        sip.observed = "missing" if outcome == "uncertain" else "connected"
        await runner.execute(claim_job(calls), sip)
        assert sip.dials == 1
        assert sip.observations == 1
        with factory() as sql:
            assert sql.get(CallRequestRow, result.call_request_id).state == (
                "uncertain" if outcome == "uncertain" else "connected"
            )


@pytest.mark.asyncio
async def test_crash_after_intent_or_expired_lease_only_reconciles(calls):
    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    work = runner.prepare(job)
    assert work.action == "dial"
    with factory.begin() as sql:
        sql.get(JobRow, job.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    recovered = claim_job(calls)
    sip = SIP(observed="missing")
    await runner.execute(recovered, sip)
    assert sip.dials == 0 and sip.observations == 1
    # A late response can establish connection but cannot initiate another call.
    runner.settle(job, work, CallObservation("connected", "PA_late", "SIP_late"))
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).attempt_count == 1


@pytest.mark.asyncio
async def test_cancellation_racing_with_dispatch_cleans_late_call(calls):
    result, job = prepare_ready(calls)
    factory, service, _, claim, runner = calls
    work = runner.prepare(job)
    with factory.begin() as sql:
        row = sql.get(CallRequestRow, result.call_request_id)
        service(sql).cancel(
            claim, row.id, CallAction(expected_revision=row.revision, reason="Stop"), "cancel"
        )
    runner.settle(job, work, CallObservation("connected", "PA_late", "SIP_late"))
    sip = SIP()
    await runner.execute(claim_job(calls), sip)
    assert sip.dials == 0 and sip.terminations == 1
    with factory() as sql:
        row = sql.get(CallRequestRow, result.call_request_id)
        assert row.state == "cancelled"
        attempt = sql.scalar(select(CallAttemptRow).where(CallAttemptRow.request_id == row.id))
        assert sql.get(SessionRow, attempt.runtime_session_id).livekit_room is None
        assert sql.get(ClaimSessionRow, attempt.claim_session_id).status == "cancelled"


@pytest.mark.asyncio
async def test_cancel_uncertain_is_not_falsely_resolved(calls):
    result, job = prepare_ready(calls)
    factory, service, _, claim, runner = calls
    sip = SIP(DialFailure("network_timeout"))
    await runner.execute(job, sip)
    with factory.begin() as sql:
        row = sql.get(CallRequestRow, result.call_request_id)
        service(sql).cancel(
            claim, row.id, CallAction(expected_revision=row.revision, reason="Stop"), "cancel"
        )
    await runner.execute(claim_job(calls), sip)
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).state == "uncertain"
    assert sip.dials == 1 and sip.terminations == 1


def test_webhook_dedup_and_old_terminal_events(calls):
    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    work = runner.prepare(job)
    event = api.WebhookEvent(
        id="EV_" + uuid4().hex,
        event="participant_joined",
        created_at=int(datetime.now(UTC).timestamp()),
        room=api.Room(name=work.target.room),
        participant=api.ParticipantInfo(
            identity=work.target.participant,
            sid="PA_test",
            kind=api.ParticipantInfo.SIP,
            attributes={
                "sip.callID": "SIP_test",
                "sip.callStatus": "active",
                "xymphony.call_attempt": str(work.attempt_id),
            },
        ),
    )
    with factory.begin() as sql:
        assert accept_event(sql, event)
        assert not accept_event(sql, event)
        event.id = "EV_" + uuid4().hex
        event.participant.identity = "unrelated"
        assert not accept_event(sql, event)
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).state == "initiating"
        assert (
            len(
                sql.scalars(
                    select(CallEventRow).where(CallEventRow.attempt_id == work.attempt_id)
                ).all()
            )
            == 1
        )


@pytest.mark.parametrize("setting", ["disabled", "destination", "country", "budget", "consent"])
def test_safety_configuration_fails_closed(calls, setting):
    factory, service, body, claim, _ = calls
    with factory.begin() as sql:
        store = service(sql)
        if setting == "disabled":
            store.settings.telephony_enabled = False
        if setting == "destination":
            store.settings.telephony_destinations = {}
        if setting == "country":
            store.settings.telephony_allowed_countries = []
        if setting == "budget":
            store.settings.telephony_daily_budget_microunits = 0
        with pytest.raises((AppError, ValidationError)):
            if setting == "consent":
                body = CallCreate.model_validate({**body.model_dump(), "consent_reference": ""})
            store.create(claim, body, uuid4().hex)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("connected", "queued"),
        ("completed", "connected"),
        ("cancelled", "initiating"),
        ("ready", "ringing"),
    ],
)
def test_invalid_transitions(before, after):
    with pytest.raises(ConflictError):
        transition(before, after)


def test_signed_webhook_http_authentication(client, calls, monkeypatch):
    import base64
    import hashlib
    import json

    from xymphony_api.routes import telephony_webhooks

    factory, service, _, _, _ = calls
    with factory() as sql:
        base = service(sql).base
    monkeypatch.setattr(telephony_webhooks, "get_settings", lambda: base)

    def post(body, corrupt=False):
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        token = (
            api.AccessToken(base.livekit_api_key, base.livekit_api_secret)
            .with_sha256(digest)
            .to_jwt()
        )
        return client.post(
            "/v1/webhooks/livekit",
            content=body + (" " if corrupt else ""),
            headers={"Authorization": token, "Content-Type": "application/webhook+json"},
        )

    body = json.dumps(
        {
            "id": "EV_unknown",
            "event": "room_finished",
            "createdAt": 1234,
            "room": {"name": "unknown"},
        }
    )
    assert post(body).status_code == 204
    assert post(body, corrupt=True).status_code == 401
    assert post('{"id":"missing-fields"}').status_code == 422
    assert post("not json").status_code == 401
    assert (
        client.post(
            "/v1/webhooks/livekit", content=body, headers={"Authorization": "invalid"}
        ).status_code
        == 401
    )


def test_call_api_auth_scoping_and_job_cancel_guard(client, calls, monkeypatch):
    from xymphony_api.routes import claim_calls

    factory, service, body, claim, _ = calls
    with factory() as sql:
        store = service(sql)
        project = store.project_id
        config, base = store.settings, store.base
    monkeypatch.setattr(claim_calls, "TelephonySettings", lambda: config)
    monkeypatch.setattr(claim_calls, "get_settings", lambda: base)
    url = f"/v1/projects/{project}/claims/{claim}/calls"
    response = client.post(
        url, json=body.model_dump(mode="json"), headers={"Idempotency-Key": "http-create"}
    )
    assert response.status_code == 201, response.text
    request_id = response.json()["call_request_id"]
    assert client.get(url + "/" + request_id).status_code == 200
    assert client.get(url.replace(str(claim), str(uuid4())) + "/" + request_id).status_code == 404
    assert client.get(url.replace(str(project), str(uuid4())) + "/" + request_id).status_code == 404
    assert (
        client.post(
            url,
            json=body.model_dump(mode="json"),
            headers={"Authorization": "", "Idempotency-Key": "no-auth"},
        ).status_code
        == 401
    )
    with factory() as sql:
        job_id = sql.scalar(select(JobRow.id).where(JobRow.project_id == project))
    assert client.post(f"/v1/projects/{project}/jobs/{job_id}/cancel").status_code == 409
    with factory.begin() as sql:
        sql.scalar(
            select(MembershipRow).where(MembershipRow.user_id == service(sql).actor_id)
        ).role = "viewer"
    assert (
        client.post(
            url, json=body.model_dump(mode="json"), headers={"Idempotency-Key": "viewer"}
        ).status_code
        == 403
    )


@pytest.mark.asyncio
async def test_explicit_busy_retry_is_bounded_and_creates_distinct_associations(calls):
    result, job = prepare_ready(calls, retry_enabled=True)
    factory, _, _, _, runner = calls
    sip = SIP(DialFailure("sip_486", "busy"))
    await runner.execute(job, sip)
    with factory.begin() as sql:
        request = sql.get(CallRequestRow, result.call_request_id)
        assert request.state == "scheduled"
        request.scheduled_at = datetime.now(UTC) - timedelta(seconds=1)
    runner.prepare(claim_job(calls))
    with factory.begin() as sql:
        attempts = sql.scalars(
            select(CallAttemptRow)
            .where(CallAttemptRow.request_id == result.call_request_id)
            .order_by(CallAttemptRow.number)
        ).all()
        assert len(attempts) == 2
        assert attempts[0].room != attempts[1].room
        assert attempts[0].runtime_session_id != attempts[1].runtime_session_id
        runtime = sql.get(SessionRow, attempts[1].runtime_session_id)
        runtime.status = "active"
        current = attempts[1]
        runtime_id, room, org, project = (
            runtime.id,
            current.room,
            runtime.organization_id,
            runtime.project_id,
        )
    coordinator = WorkerCoordinator(factory)
    worker = coordinator.register(organization_id=org, project_id=project, identity="retry-ready")
    assert coordinator.claim(worker, runtime_id)
    with factory.begin() as sql:
        acknowledge_ready(sql, runtime_id, worker, coordinator.generation(worker, runtime_id), room)
    await runner.execute(claim_job(calls), sip)
    with factory() as sql:
        request = sql.get(CallRequestRow, result.call_request_id)
        assert request.state == "busy" and request.attempt_count == 2
    assert sip.dials == 2


@pytest.mark.asyncio
async def test_normal_hangup_terminates_room_without_completing_intake(calls):
    result, job = prepare_ready(calls)
    sip = SIP()
    runner = calls[4]
    await runner.execute(job, sip)
    sip.observed = "missing"
    await runner.execute(claim_job(calls), sip)
    await runner.execute(claim_job(calls), sip)
    assert sip.terminations == 1
    with calls[0]() as sql:
        request = sql.get(CallRequestRow, result.call_request_id)
        assert request.state == "completed"
        assert calls[1](sql).claims.get(request.claim_id).claim.status != "completed"


@pytest.mark.asyncio
async def test_offline_audio_stt_claim_runtime_tts_and_persistence(calls, monkeypatch):
    import json

    from tests.integration.claims.test_runtime import answers
    from tests.unit.runtime.bridge_helpers import bridge_transport_config

    from xymphony_api.telephony.readiness import claim_greeting
    from xymphony_contracts.llm import LLMToolCall
    from xymphony_contracts.stt import STTTranscriptChunk
    from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
    from xymphony_providers.fake_stt import FakeSTTProvider
    from xymphony_providers.fake_tts import FakeTTSProvider
    from xymphony_realtime import FakeMediaTransport
    from xymphony_runtime_worker import bootstrap

    result, job = prepare_ready(calls)
    factory, service, _, claim, runner = calls
    await runner.execute(job, SIP())
    with factory() as sql:
        attempt = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        runtime_id, worker, generation, room = (
            attempt.runtime_session_id,
            attempt.worker_id,
            attempt.worker_generation,
            attempt.room,
        )
        base = service(sql).base

    def guard(sql):
        WorkerCoordinator.assert_owner(sql, worker, runtime_id, generation)

    stt = FakeSTTProvider(
        chunks=[
            STTTranscriptChunk(
                text="At Fictional Oak Street. Damage is 125.50",
                is_final=True,
                start_ms=0,
                end_ms=500,
            )
        ]
    )
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="audio-proposal",
                        name="propose_claim_fields",
                        arguments=json.dumps({"proposals": answers()}),
                    ),
                )
            ),
            FakeLLMResponse(chunks=["Saved for operator review."]),
        ]
    )
    tts, transport = FakeTTSProvider(), FakeMediaTransport()
    monkeypatch.setattr(bootstrap, "get_settings", lambda: base)
    monkeypatch.setattr(bootstrap, "get_session_factory", lambda _: factory)
    with factory() as sql:
        components = bootstrap.build_voice_worker_from_db(
            sql,
            runtime_id,
            transport=transport,
            llm_provider=llm,
            stt_provider=stt,
            tts_provider=tts,
            guard=guard,
        )
    run_task = asyncio.create_task(components.bridge.run(bridge_transport_config(room_name=room)))
    try:
        for _ in range(100):
            if transport.connect_calls:
                break
            await asyncio.sleep(0.01)
        with factory.begin() as sql:
            assert claim_greeting(sql, runtime_id, worker, generation)
            assert not claim_greeting(sql, runtime_id, worker, generation)
        await components.bridge.announce("Hello. Can you describe what happened?")
        assert transport.published_output_frames and not components.runtime.turns
        await transport.simulate_speech_utterance(
            "expected-customer", b"\x01\x00" * 8000, duration_ms=500
        )
        for _ in range(200):
            if len(llm.requests) >= 2 and len(tts.requests) >= 2:
                break
            await asyncio.sleep(0.01)
        assert stt.received_frames and len(llm.requests) == 2 and len(tts.requests) == 2
        with factory.begin() as sql:
            snapshot = service(sql).claims.get(claim)
            assert snapshot.form.fields["incidentLocation"].value == "Fictional Oak Street"
            assert snapshot.form.fields["incidentLocation"].confirmation is None
    finally:
        await components.bridge.shutdown()
        await asyncio.wait_for(run_task, 5)


@pytest.mark.asyncio
async def test_preflight_cancellation_does_not_invoke_provider(calls):
    result, job = prepare_ready(calls)
    factory, service, _, claim, runner = calls
    work = runner.prepare(job)
    with factory.begin() as sql:
        row = sql.get(CallRequestRow, result.call_request_id)
        service(sql).cancel(
            claim, row.id, CallAction(expected_revision=row.revision, reason="Stop"), "stop"
        )
    sip = SIP()
    await runner.perform(job, work, sip)
    assert sip.dials == 0
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).state == "cancelled"


@pytest.mark.asyncio
async def test_exhausted_job_recovery_never_redials_intent(calls):
    from xymphony_api.telephony.jobs import recover_jobs

    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    runner.prepare(job)
    with factory.begin() as sql:
        for row in sql.scalars(select(JobRow).where(JobRow.project_id == job.project_id)):
            row.status = "failed"
    recover_jobs(factory)
    sip = SIP(observed="missing")
    await runner.execute(claim_job(calls), sip)
    assert sip.dials == 0 and sip.observations == 1
    with factory() as sql:
        assert sql.get(CallRequestRow, result.call_request_id).state == "uncertain"


def test_global_capacity_and_budget_admission(calls):
    from xymphony_api.claims.contracts import Registration

    factory, service, body, claim, runner = calls
    first = create(calls)
    runner.prepare(claim_job(calls))
    with factory.begin() as sql:
        store = service(sql)
        second = store.claims.register(
            Registration(
                requester_name="Second fictional claimant",
                contact_phone="+14155550128",
                assistance_mode="immediate",
            ),
            "second-claim",
        )
        second_body = body.model_copy(update={"expected_claim_revision": 1})
        second_call = store.create(second.snapshot.claim.claim_id, second_body, "second-call")
        project = store.project_id
    job = JobLedger(factory).claim(uuid4(), kinds=("claim_call",), project_id=project)
    assert runner.prepare(job) is None
    with factory() as sql:
        assert sql.get(CallRequestRow, second_call.call_request_id).attempt_count == 0
    # Keep the first leg active: neither a second job nor another claim bypasses capacity.
    with factory.begin() as sql:
        store = service(sql)
        assert sql.get(CallRequestRow, first.call_request_id).state == "preparing"
        store.settings.telephony_concurrency = 2
        store.settings.telephony_daily_budget_microunits = 100
        for queued in sql.scalars(
            select(JobRow).where(JobRow.project_id == project, JobRow.status == "queued")
        ):
            queued.available_at = datetime.now(UTC) + (
                timedelta(seconds=-1)
                if queued.payload["request_id"] == str(second_call.call_request_id)
                else timedelta(hours=1)
            )
    job = JobLedger(factory).claim(uuid4(), kinds=("claim_call",), project_id=project)
    runner.prepare(job)
    with factory() as sql:
        request = sql.get(CallRequestRow, second_call.call_request_id)
        assert request.attempt_count == 0
        assert request.failure_code == "call_budget_exhausted"


@pytest.mark.parametrize("terminal", ["cancelled", "completed", "failed"])
def test_delayed_authenticated_events_never_resurrect_terminal_call(calls, terminal):
    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    work = runner.prepare(job)
    provider_id = "SIP_current_" + str(work.attempt_id)
    with factory.begin() as sql:
        request = sql.get(CallRequestRow, result.call_request_id)
        attempt = sql.get(CallAttemptRow, work.attempt_id)
        request.state = attempt.state = terminal
        attempt.provider_call_id = provider_id
    event = api.WebhookEvent(
        id="EV_" + uuid4().hex,
        event="participant_joined",
        created_at=1234,
        room=api.Room(name=work.target.room),
        participant=api.ParticipantInfo(
            identity=work.target.participant,
            kind=api.ParticipantInfo.SIP,
            attributes={
                "xymphony.call_attempt": str(work.attempt_id),
                "sip.callID": provider_id,
                "sip.callStatus": "active",
            },
        ),
    )
    with factory.begin() as sql:
        assert accept_event(sql, event)
        assert sql.get(CallRequestRow, result.call_request_id).state == terminal
        event.id = "EV_" + uuid4().hex
        event.participant.attributes["sip.callID"] = "SIP_previous"
        assert not accept_event(sql, event)


def test_public_sessions_cannot_join_private_telephone_rooms(client, calls):
    from xymphony_api.models import AgentVersionRow

    factory, service, body, _, _ = calls
    with factory() as sql:
        project = service(sql).project_id
        version = sql.get(AgentVersionRow, body.agent_version_id)
        agent = version.agent_id
    for channel in ("playground", "telephony"):
        response = client.post(
            f"/v1/projects/{project}/sessions",
            json={
                "agent_id": str(agent),
                "agent_version_id": str(body.agent_version_id),
                "channel": channel,
                "livekit_room": "claim-call-private",
            },
        )
        assert response.status_code == 422
        assert response.json()["code"] == "room_server_owned"
    assert client.post("/v1/dev/livekit/token", params={
        "room":"claim-call-private", "identity":"unrelated",
    }).status_code == 403


@pytest.mark.asyncio
async def test_runtime_failure_requests_durable_cleanup(calls):
    from xymphony_api.telephony.readiness import runtime_failed

    result, job = prepare_ready(calls)
    factory, _, _, _, runner = calls
    sip = SIP()
    await runner.execute(job, sip)
    with factory.begin() as sql:
        attempt = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        runtime_failed(
            sql, attempt.runtime_session_id, attempt.worker_id, attempt.worker_generation
        )
    await runner.execute(claim_job(calls), sip)
    assert sip.terminations == 1
    with factory() as sql:
        request = sql.get(CallRequestRow, result.call_request_id)
        assert request.state == "cancelled" and request.failure_code == "call_runtime_failed"
