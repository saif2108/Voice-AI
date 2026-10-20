"""M10 against unique PostgreSQL DBs and deterministic provider/worker evidence."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.integration.claims.test_telephony import SIP, calls, prepare_ready  # noqa: F401

from xymphony_api.errors import AppError
from xymphony_api.jobs import JobLedger
from xymphony_api.models import MembershipRow, UserRow
from xymphony_api.telephony.handoff import HandoffCommand, Handoffs, assert_ai_control
from xymphony_api.telephony.handoff_jobs import acknowledge_yield, execute_handoff, recover_handoffs
from xymphony_api.telephony.handoff_models import HandoffAuditRow, HandoffRow
from xymphony_api.telephony.handoff_provider import HandoffObservation, HandoffSettings
from xymphony_api.telephony.models import CallAttemptRow


class Human:
    """Only in tests; never selectable by environment in a deployed worker."""

    def __init__(self, factory):
        self.factory, self.invites, self.releases = factory, 0, 0
        self.state, self.crash = "accepted", False

    async def invite(self, target):
        assert self.factory.kw["bind"].pool.checkedout() == 0
        self.invites += 1
        if self.crash:
            raise TimeoutError("sensitive provider details must not escape")
        return HandoffObservation("accepted", "test-operator-" + target.handoff_id)

    async def observe(self, target):
        assert self.factory.kw["bind"].pool.checkedout() == 0
        return HandoffObservation(
            self.state,
            "test-operator-" + target.handoff_id if self.state in {"accepted", "joined"} else None,
        )

    async def release(self, target):
        self.releases += 1
        self.state = "missing"


@pytest.fixture
def handoff(calls):  # noqa: F811
    factory, service, _, claim, runner = calls
    result, job = prepare_ready(calls)
    asyncio.run(runner.execute(job, SIP()))
    with factory() as sql:
        attempt = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        actor, project = service(sql).actor_id, attempt.project_id
        attempt_id = attempt.id
    settings = HandoffSettings(_env_file=None, enabled=True, operators={str(actor): "+14155550129"})

    def command(action, revision=0, key=None, who=None):
        with factory.begin() as sql:
            return Handoffs(sql, project, who or actor, settings).command(
                claim,
                attempt_id,
                HandoffCommand(
                    action=action, expected_revision=revision, reason="operator_request"
                ),
                key or uuid4().hex,
            )

    requested = command("request")
    return factory, actor, project, claim, attempt_id, settings, command, requested


def tick(handoff, human):
    factory, _, project, *_ = handoff
    recover_handoffs(factory)
    ledger = JobLedger(factory)
    job = ledger.claim(uuid4(), kinds=("claim_handoff",), project_id=project)
    assert job
    asyncio.run(execute_handoff(factory, job, human, handoff[5]))
    ledger.finish(job)


def yielded(handoff):
    factory, *_, requested = handoff
    with factory.begin() as sql:
        a = sql.get(CallAttemptRow, requested.attempt_id)
        acknowledge_yield(sql, a.runtime_session_id, a.worker_id, a.worker_generation)


def state(handoff):
    with handoff[0]() as sql:
        return sql.get(HandoffRow, handoff[-1].id).state


def test_human_join_requires_yield_and_authoritative_observation(handoff):
    command, requested = handoff[-2:]
    human = Human(handoff[0])
    accepted = command("accept", requested.revision)
    preparing = command("start", accepted.revision)
    assert preparing.state == "preparing" and not preparing.ai_yielded_at
    tick(handoff, human)
    assert human.invites == 0
    yielded(handoff)
    tick(handoff, human)
    assert state(handoff) == "waiting" and human.invites == 1
    tick(handoff, human)
    assert state(handoff) == "waiting" and human.invites == 1
    human.state = "joined"
    tick(handoff, human)
    assert state(handoff) == "active"
    with handoff[0]() as sql:
        row = sql.get(HandoffRow, requested.id)
        assert row.human_joined_at and row.ai_yielded_at and row.provider_accepted_at
        with pytest.raises(AppError, match="AI control"):
            assert_ai_control(sql, requested.runtime_session_id)
        context = Handoffs(sql, handoff[2], handoff[1]).context(row.id)
        assert (
            context["generated_summary"] is None and context["provenance"] == "persisted_claim_form"
        )
        revision = row.revision
    command("release", revision)
    tick(handoff, human)
    assert state(handoff) == "released" and human.releases == 1
    with handoff[0]() as sql:
        with pytest.raises(AppError):
            assert_ai_control(sql, requested.runtime_session_id)


def test_concurrent_acceptance_single_winner(handoff):
    factory, actor, project, *_ = handoff
    command, requested = handoff[-2:]
    other = uuid4()
    with factory.begin() as sql:
        membership = sql.scalar(select(MembershipRow).where(MembershipRow.user_id == actor))
        sql.add(
            UserRow(
                id=other, email=uuid4().hex + "@example.test", password_hash="not-login-capable"
            )
        )
        sql.flush()
        sql.add(
            MembershipRow(user_id=other, organization_id=membership.organization_id, role="admin")
        )

    def accept(who):
        try:
            return command("accept", requested.revision, who=who).owner_id
        except AppError:
            return None

    with ThreadPoolExecutor(2) as pool:
        winners = list(pool.map(accept, [actor, other]))
    assert sum(x is not None for x in winners) == 1


def test_idempotency_and_scope(handoff):
    command, requested = handoff[-2:]
    key = uuid4().hex
    first = command("accept", requested.revision, key)
    assert command("accept", requested.revision, key) == first
    assert command("request").id == requested.id
    with pytest.raises(AppError):
        command("reject", first.revision, key)
    with handoff[0]() as sql:
        with pytest.raises(AppError):
            Handoffs(sql, uuid4(), handoff[1]).get(requested.id)
        with pytest.raises(AppError):
            Handoffs(sql, handoff[2], uuid4()).get(requested.id)


def test_ambiguous_invite_is_never_redialled(handoff):
    command, requested = handoff[-2:]
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    yielded(handoff)
    human = Human(handoff[0])
    human.crash = True
    tick(handoff, human)
    assert state(handoff) == "uncertain" and human.invites == 1
    with handoff[0]() as sql:
        row = sql.get(HandoffRow, requested.id)
        assert row.error_code == "handoff_outcome_unknown" and row.human_joined_at is None
        revision = row.revision
    command("reconcile", revision)
    human.state = "joined"
    tick(handoff, human)
    assert state(handoff) == "active" and human.invites == 1


@pytest.mark.parametrize("action", ["start", "release", "reconcile"])
def test_invalid_pending_transitions(handoff, action):
    with pytest.raises(AppError):
        handoff[-2](action, handoff[-1].revision)


def test_ended_expired_and_disabled(handoff):
    factory, actor, project, claim, attempt, _, command, requested = handoff
    accepted = command("accept", requested.revision)
    with factory.begin() as sql:
        with pytest.raises(AppError):
            Handoffs(sql, project, actor, HandoffSettings(_env_file=None)).command(
                claim,
                attempt,
                HandoffCommand(
                    action="start", expected_revision=accepted.revision, reason="operator_request"
                ),
                uuid4().hex,
            )
    with factory.begin() as sql:
        row = sql.get(HandoffRow, requested.id)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(AppError):
        command("start", accepted.revision)
    tick(handoff, Human(factory))
    assert state(handoff) == "expired"


def test_failed_yield_never_invites(handoff):
    command, requested = handoff[-2:]
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    with handoff[0].begin() as sql:
        row = sql.get(HandoffRow, requested.id)
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    human = Human(handoff[0])
    tick(handoff, human)
    assert state(handoff) == "uncertain" and human.invites == 0


def test_wrong_worker_cannot_acknowledge(handoff):
    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    with handoff[0].begin() as sql:
        with pytest.raises(RuntimeError):
            acknowledge_yield(sql, handoff[-1].runtime_session_id, uuid4(), 123)


def test_call_ending_during_handoff(handoff):
    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    with handoff[0].begin() as sql:
        a = sql.get(CallAttemptRow, handoff[-1].attempt_id)
        a.state, a.ended_at = "completed", datetime.now(UTC)
    human = Human(handoff[0])
    tick(handoff, human)
    assert state(handoff) == "ended" and human.invites == 0


def test_audit_contains_metadata_only(handoff):
    with handoff[0]() as sql:
        audit = sql.scalars(
            select(HandoffAuditRow).where(HandoffAuditRow.handoff_id == handoff[-1].id)
        ).all()
        assert audit and all("transcript" not in str(r.result) for r in audit)


def test_api_roles_auth_scope_and_context(handoff, client):
    from xymphony_api.auth import issue_token
    from xymphony_api.config import get_settings

    factory, actor, project, claim, attempt, *_ = handoff
    headers = {"Authorization": "Bearer " + issue_token(actor, get_settings())}
    path = f"/v1/projects/{project}/supervision/handoffs"
    result = client.get(path, headers=headers)
    assert result.status_code == 200 and len(result.json()) == 1
    assert result.headers["cache-control"] == "no-store, private"
    context = client.get(path + f"/{handoff[-1].id}/context", headers=headers)
    assert context.status_code == 200 and context.json()["generated_summary"] is None
    assert client.get(path.replace(str(project), str(uuid4())), headers=headers).status_code == 404
    client.headers.clear()
    assert client.get(path).status_code == 401
    with factory.begin() as sql:
        membership = sql.scalar(select(MembershipRow).where(MembershipRow.user_id == actor))
        membership.role = "developer"
    assert client.get(path, headers=headers).status_code == 403
    body = dict(action="accept", expected_revision=handoff[-1].revision, reason="operator_request")
    assert (
        client.post(
            f"/v1/projects/{project}/claims/{claim}/call-history/{attempt}/handoff",
            json=body,
            headers={**headers, "Idempotency-Key": uuid4().hex},
        ).status_code
        == 403
    )


def test_runtime_escalation_is_durable_and_late_proposals_are_fenced(handoff):
    from xymphony_api.claims.runtime_adapter import RuntimeClaimAdapter
    from xymphony_api.turn_receipts import PostgresTurnBoundary
    from xymphony_runtime.cancellation import EventCancellationToken
    from xymphony_tools.domain import ToolExecutionContext

    factory, _, project, _, _, _, command, requested = handoff
    with factory() as sql:
        a = sql.get(CallAttemptRow, requested.attempt_id)
        worker, generation = a.worker_id, a.worker_generation
    from xymphony_api.worker_coordination import WorkerCoordinator

    def guard(sql):
        WorkerCoordinator.assert_owner(sql, worker, requested.runtime_session_id, generation)

    adapter = RuntimeClaimAdapter(factory, project, requested.runtime_session_id, guard)
    turn = uuid4()
    boundary = PostgresTurnBoundary(
        factory, session_id=requested.runtime_session_id, project_id=project, guard=guard
    )
    boundary.begin(turn)
    boundary.running(turn, "Please get a human")
    asyncio.run(adapter.context(turn))
    context = ToolExecutionContext(
        project_id=str(project), session_id=str(requested.runtime_session_id), turn_id=str(turn)
    )
    response = asyncio.run(
        adapter.escalate("customer_request", context=context, cancel=EventCancellationToken())
    )
    assert response["request_id"] == str(requested.id) and response["state"] == "pending"
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    with pytest.raises(Exception, match="human handoff"):
        asyncio.run(adapter.context(turn))
    from xymphony_api.claims.service import ClaimService
    from xymphony_tools.errors import ToolExecutionFailure

    with factory() as sql:
        before = ClaimService(sql, project, handoff[1]).get(handoff[3]).form.form_revision
    with pytest.raises(ToolExecutionFailure, match="human_control_requested"):
        asyncio.run(
            adapter.propose(
                [{"field_id": "incidentLocation", "value": "Late model output"}],
                context=context,
                cancel=EventCancellationToken(),
            )
        )
    with factory() as sql:
        assert ClaimService(sql, project, handoff[1]).get(handoff[3]).form.form_revision == before


def test_supervisor_revocation_and_disconnection_never_claim_active(handoff):
    factory, actor, *_ = handoff
    command, requested = handoff[-2:]
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    yielded(handoff)
    with factory.begin() as sql:
        sql.scalar(select(MembershipRow).where(MembershipRow.user_id == actor)).role = "viewer"
    human = Human(factory)
    tick(handoff, human)
    assert state(handoff) == "uncertain" and human.invites == 0


def test_operator_disconnect_keeps_ai_fenced(handoff):
    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    yielded(handoff)
    human = Human(handoff[0])
    tick(handoff, human)
    human.state = "joined"
    tick(handoff, human)
    human.state = "missing"
    tick(handoff, human)
    assert state(handoff) == "uncertain"
    with handoff[0]() as sql:
        with pytest.raises(AppError):
            assert_ai_control(sql, handoff[-1].runtime_session_id)


def test_signed_operator_events_are_hints_deduplicated_not_success(handoff):
    from livekit import api

    from xymphony_api.telephony.events import accept_event

    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    with handoff[0].begin() as sql:
        row = sql.get(HandoffRow, handoff[-1].id)
        a = sql.get(CallAttemptRow, row.attempt_id)
        event = api.WebhookEvent(
            id=uuid4().hex,
            event="participant_joined",
            created_at=int(datetime.now(UTC).timestamp()),
            room=api.Room(name=a.room),
            participant=api.ParticipantInfo(
                identity=row.operator_identity,
                kind=api.ParticipantInfo.SIP,
                attributes={"xymphony.handoff": str(row.id), "sip.callID": "operator-call"},
            ),
        )
        assert accept_event(sql, event)
        assert not accept_event(sql, event)
        assert row.state == "preparing" and row.human_joined_at is None
        event.id = uuid4().hex
        event.participant.attributes["xymphony.handoff"] = str(uuid4())
        assert not accept_event(sql, event)


def test_lost_lease_after_invite_cannot_publish_or_redial(handoff):
    from xymphony_api.job_models import JobRow

    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    yielded(handoff)
    factory, _, project, *_ = handoff
    ledger = JobLedger(factory)
    job = ledger.claim(uuid4(), kinds=("claim_handoff",), project_id=project)

    class LeaseLost(Human):
        async def invite(self, target):
            result = await super().invite(target)
            with factory.begin() as sql:
                sql.get(JobRow, job.id).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            return result

    human = LeaseLost(factory)
    with pytest.raises(RuntimeError, match="ownership lost"):
        asyncio.run(execute_handoff(factory, job, human, handoff[5]))
    assert state(handoff) == "inviting" and human.invites == 1
    replacement = ledger.claim(uuid4(), kinds=("claim_handoff",), project_id=project)
    human.state = "joined"
    asyncio.run(execute_handoff(factory, replacement, human, handoff[5]))
    ledger.finish(replacement)
    assert state(handoff) == "active" and human.invites == 1


def test_end_call_uses_existing_orchestrator_and_waits_for_evidence(handoff, calls):  # noqa: F811
    from tests.integration.claims.test_telephony import claim_job

    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    yielded(handoff)
    human = Human(handoff[0])
    tick(handoff, human)
    human.state = "joined"
    tick(handoff, human)
    with handoff[0]() as sql:
        revision = sql.get(HandoffRow, handoff[-1].id).revision
    result = handoff[-2]("end_call", revision)
    assert result.state == "active" and result.error_code == "call_end_requested"
    tick(handoff, human)
    assert state(handoff) == "active"  # An end command is not a verified call ending.
    sip = SIP()
    asyncio.run(calls[-1].execute(claim_job(calls), sip))
    assert sip.terminations == 1 and state(handoff) == "ended"


def test_optional_runtime_failure_escalates_without_hanging_up(handoff, monkeypatch):
    from xymphony_api.telephony.readiness import runtime_failed

    monkeypatch.setenv("HANDOFF_ENABLED", "true")
    with handoff[0].begin() as sql:
        a = sql.get(CallAttemptRow, handoff[-1].attempt_id)
        runtime_failed(sql, a.runtime_session_id, a.worker_id, a.worker_generation)
        from xymphony_api.telephony.models import CallRequestRow

        assert not sql.get(CallRequestRow, a.request_id).cancel_requested
    assert state(handoff) == "pending"


def test_configured_tool_failure_threshold_uses_durable_current_worker_records(calls, monkeypatch):  # noqa: F811
    from xymphony_api.models import ExecutionOperationRow, SessionRow
    from xymphony_api.telephony.handoff_jobs import recover_failure_escalations

    result, job = prepare_ready(calls)
    factory, *_ = calls
    asyncio.run(calls[-1].execute(job, SIP()))
    with factory.begin() as sql:
        a = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        runtime = sql.get(SessionRow, a.runtime_session_id)
        for _ in range(2):
            sql.add(
                ExecutionOperationRow(
                    trace_id=uuid4().hex,
                    span_id=uuid4().hex[:16],
                    organization_id=runtime.organization_id,
                    project_id=a.project_id,
                    session_id=runtime.id,
                    agent_id=runtime.agent_id,
                    agent_version_id=runtime.agent_version_id,
                    kind="tool.execute",
                    status="error",
                    started_at=datetime.now(UTC),
                    duration_ms=1,
                    worker_id=a.worker_id,
                    assignment_generation=a.worker_generation,
                )
            )
        attempt_id = a.id
    monkeypatch.setenv("HANDOFF_TOOL_FAILURE_THRESHOLD", "2")
    recover_failure_escalations(factory)
    recover_failure_escalations(factory)
    with factory() as sql:
        rows = sql.scalars(select(HandoffRow).where(HandoffRow.attempt_id == attempt_id)).all()
        assert len(rows) == 1 and rows[0].source == "runtime_failure"


def test_duration_threshold_is_opt_in_and_preserves_call(calls, monkeypatch):  # noqa: F811
    from tests.integration.claims.test_telephony import claim_job

    from xymphony_api.telephony.models import CallRequestRow

    result, job = prepare_ready(calls)
    factory, *_ = calls
    asyncio.run(calls[-1].execute(job, SIP()))
    with factory.begin() as sql:
        a = sql.scalar(
            select(CallAttemptRow).where(CallAttemptRow.request_id == result.call_request_id)
        )
        a.connected_at = datetime.now(UTC) - timedelta(seconds=31)
        attempt_id = a.id
    monkeypatch.setenv("HANDOFF_ESCALATION_DURATION_SECONDS", "30")
    asyncio.run(calls[-1].execute(claim_job(calls), SIP()))
    with factory() as sql:
        row = sql.scalar(select(HandoffRow).where(HandoffRow.attempt_id == attempt_id))
        assert row.source == "policy_threshold"
        assert not sql.get(CallRequestRow, result.call_request_id).cancel_requested


def test_end_during_invite_cleans_up_only_operator(handoff):
    accepted = handoff[-2]("accept", handoff[-1].revision)
    handoff[-2]("start", accepted.revision)
    yielded(handoff)

    class EndDuringInvite(Human):
        async def invite(self, target):
            result = await super().invite(target)
            with handoff[0].begin() as sql:
                a = sql.get(CallAttemptRow, handoff[-1].attempt_id)
                a.state, a.ended_at = "completed", datetime.now(UTC)
            return result

    human = EndDuringInvite(handoff[0])
    tick(handoff, human)
    assert state(handoff) == "ended"
    tick(handoff, human)
    assert human.releases == 1 and state(handoff) == "ended"
    with handoff[0]() as sql:
        assert sql.get(HandoffRow, handoff[-1].id).error_code is None


def test_release_intent_survives_an_ambiguous_late_invite(handoff):
    command, requested = handoff[-2:]
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    yielded(handoff)
    human = Human(handoff[0])
    human.crash = True
    tick(handoff, human)
    with handoff[0]() as sql:
        revision = sql.get(HandoffRow, requested.id).revision
    command("release", revision)
    human.state = "missing"
    tick(handoff, human)
    assert state(handoff) == "uncertain"  # Empty poll does not resolve timed-out dispatch.
    with handoff[0]() as sql:
        revision = sql.get(HandoffRow, requested.id).revision
    command("reconcile", revision)
    human.state = "joined"
    tick(handoff, human)
    assert state(handoff) == "released" and human.invites == 1


def test_revoked_owner_can_be_released_by_another_current_admin(handoff):
    factory, actor, *_ = handoff
    command, requested = handoff[-2:]
    accepted = command("accept", requested.revision)
    command("start", accepted.revision)
    yielded(handoff)
    human = Human(factory)
    tick(handoff, human)
    human.state = "joined"
    tick(handoff, human)
    admin = uuid4()
    with factory.begin() as sql:
        member = sql.scalar(select(MembershipRow).where(MembershipRow.user_id == actor))
        member.role = "viewer"
        sql.add(
            UserRow(
                id=admin, email=uuid4().hex + "@example.test", password_hash="not-login-capable"
            )
        )
        sql.flush()
        sql.add(MembershipRow(user_id=admin, organization_id=member.organization_id, role="admin"))
        revision = sql.get(HandoffRow, requested.id).revision
    command("release", revision, who=admin)
    tick(handoff, human)
    assert state(handoff) == "released"


@pytest.mark.asyncio
async def test_actual_bridge_teardown_settles_admitted_turn_after_handoff_fence(handoff):
    from tests.unit.runtime.bridge_helpers import bridge_transport_config

    from xymphony_api.models import SessionRow, TurnReceiptRow
    from xymphony_api.turn_receipts import PostgresTurnBoundary
    from xymphony_api.worker_coordination import WorkerCoordinator
    from xymphony_contracts.media_transport import TransportConnectionState
    from xymphony_realtime import FakeMediaTransport
    from xymphony_runtime import AgentRuntime, RuntimeContext, RuntimeInput, RuntimeMediaBridge

    factory, _, project, *_ = handoff
    requested = handoff[-1]
    with factory() as sql:
        a = sql.get(CallAttemptRow, requested.attempt_id)
        session = sql.get(SessionRow, a.runtime_session_id)
        worker, generation = a.worker_id, a.worker_generation

    def lease(sql):
        WorkerCoordinator.assert_owner(sql, worker, session.id, generation)

    def autonomous(sql):
        from xymphony_api.telephony.repository import lock_scope

        lock_scope(sql, project)
        lease(sql)
        assert_ai_control(sql, session.id)

    boundary = PostgresTurnBoundary(
        factory, session_id=session.id, project_id=project, guard=autonomous, cleanup_guard=lease
    )
    runtime = AgentRuntime(
        RuntimeContext(
            session_id=session.id,
            organization_id=session.organization_id,
            project_id=project,
            agent_id=session.agent_id,
            agent_version_id=session.agent_version_id,
            config_hash=session.config_hash,
        ),
        turn_boundary=boundary,
    )
    transport = FakeMediaTransport()
    bridge = RuntimeMediaBridge(runtime=runtime, transport=transport)
    task = asyncio.create_task(bridge.run(bridge_transport_config()))
    try:
        for _ in range(100):
            if transport.connection_state == TransportConnectionState.CONNECTED:
                break
            await asyncio.sleep(0.01)
        assert transport.connection_state == TransportConnectionState.CONNECTED
        await runtime.handle_input(RuntimeInput.user_speech_started())
        turn = runtime.current_turn_id
        accepted = handoff[-2]("accept", requested.revision)
        handoff[-2]("start", accepted.revision)
        await bridge.shutdown()
        await asyncio.wait_for(task, timeout=5)
        assert (
            not runtime.running
            and transport.connection_state == TransportConnectionState.DISCONNECTED
        )
        with factory.begin() as sql:
            acknowledge_yield(sql, session.id, worker, generation)
            assert sql.get(TurnReceiptRow, turn).status in {"uncertain", "cancelled"}
            assert sql.get(HandoffRow, requested.id).ai_yielded_at
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
