"""Existing JobLedger consumer. Intent precedes I/O; recovery never redials."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import MembershipRow, ProjectRow
from xymphony_api.telephony.handoff import FENCED, TERMINAL, enqueue, transition
from xymphony_api.telephony.handoff_models import HandoffRow
from xymphony_api.telephony.handoff_provider import HandoffProvider, HandoffSettings, HandoffTarget
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow
from xymphony_api.telephony.repository import lock_scope
from xymphony_api.worker_coordination import WorkerCoordinator


def yield_requested(sql: Session, session_id: UUID) -> bool:
    row = sql.scalar(
        select(HandoffRow)
        .join(CallAttemptRow, CallAttemptRow.id == HandoffRow.attempt_id)
        .where(CallAttemptRow.runtime_session_id == session_id)
    )
    return bool(row and (row.operator_identity is not None or row.ai_yielded_at is not None))


def acknowledge_yield(sql: Session, session_id: UUID, worker_id: UUID, generation: int) -> None:
    """Only after bridge teardown actually disconnected transport and stopped runtime."""
    attempt = sql.scalar(
        select(CallAttemptRow).where(CallAttemptRow.runtime_session_id == session_id)
    )
    if attempt is None:
        return
    lock_scope(sql, attempt.project_id)
    sql.get(CallRequestRow, attempt.request_id, with_for_update=True)
    WorkerCoordinator.assert_owner(sql, worker_id, session_id, generation)
    row = sql.scalar(
        select(HandoffRow).where(HandoffRow.attempt_id == attempt.id).with_for_update()
    )
    if row and row.state not in TERMINAL and row.ai_yielded_at is None:
        row.ai_yielded_at = datetime.now(UTC)
        transition(sql, row, row.state, "ai_disconnected", kind="runtime")
        enqueue(sql, row)


def recover_handoffs(factory: sessionmaker[Session]) -> None:
    recover_failure_escalations(factory)
    with factory() as sql:
        ids = sql.execute(
            select(HandoffRow.id, HandoffRow.project_id)
            .where(
                HandoffRow.state.not_in(TERMINAL | {"uncertain"})
                | (
                    (HandoffRow.state == "ended")
                    & (HandoffRow.error_code == "operator_cleanup_pending")
                )
            )
            .order_by(HandoffRow.updated_at, HandoffRow.id)
            .limit(100)
        ).all()
    for identifier, project in ids:
        with factory.begin() as sql:
            lock_scope(sql, project)
            row = sql.get(HandoffRow, identifier, with_for_update=True)
            if row and (
                row.state not in TERMINAL | {"uncertain"}
                or (row.state == "ended" and row.error_code == "operator_cleanup_pending")
            ):
                if row.state in FENCED and datetime.now(UTC) - row.created_at > timedelta(hours=1):
                    row.error_code = "handoff_monitor_deadline"
                    transition(sql, row, "uncertain", "monitor_deadline")
                    continue
                enqueue(sql, row)
                row.updated_at = datetime.now(UTC)


async def execute_handoff(
    factory: sessionmaker[Session],
    job: JobRow,
    provider: HandoffProvider | None = None,
    settings: HandoffSettings | None = None,
) -> None:
    settings = settings or HandoffSettings()
    identifier = UUID(job.payload["handoff_id"])
    with factory.begin() as sql:
        lock_scope(sql, job.project_id)
        JobLedger.assert_owner(sql, job)
        row = sql.get(HandoffRow, identifier, with_for_update=True)
        if row is None or row.project_id != job.project_id:
            return
        cleanup = row.state == "ended" and row.error_code == "operator_cleanup_pending"
        if row.state in TERMINAL and not cleanup:
            return
        attempt = sql.get(CallAttemptRow, row.attempt_id)
        assert attempt
        request = sql.get(CallRequestRow, attempt.request_id, with_for_update=True)
        if not cleanup and (
            attempt.state != "connected" or attempt.ended_at is not None or not request
        ):
            row.error_code = "operator_cleanup_pending" if row.intent_at else row.error_code
            transition(sql, row, "ended", "call_ended")
            return
        if request and request.cancel_requested and not cleanup:
            # Cancellation intent is not evidence that the customer call ended.
            return
        now = datetime.now(UTC)
        if row.state in {"pending", "accepted"}:
            if now >= row.expires_at:
                transition(sql, row, "expired", "wait_expired")
            return

        project = sql.get(ProjectRow, row.project_id)
        assert project
        org = project.organization_id
        role = sql.scalar(
            select(MembershipRow.role).where(
                MembershipRow.organization_id == org, MembershipRow.user_id == row.owner_id
            )
        )
        if role not in {"owner", "admin"} and not row.release_requested_at and not cleanup:
            row.error_code = "supervisor_authority_lost"
            transition(sql, row, "uncertain", "authorization_lost")
            return
        if row.state == "preparing":
            if row.ai_yielded_at is None:
                if now >= row.expires_at:
                    row.error_code = "ai_yield_unconfirmed"
                    transition(sql, row, "uncertain", "yield_timeout")
                return
            if provider is None and not settings.supports(row.owner_id):
                row.error_code = "handoff_provider_unavailable"
                transition(sql, row, "failed", "provider_unavailable")
                return
            row.intent_at = now
            transition(sql, row, "inviting", "invite_intent")
            action = "invite"
        else:
            action = "release" if row.release_requested_at or cleanup else "observe"
        # All later executions observe the persisted identity. Never re-invite.
        if not row.operator_identity or row.owner_id is None:
            row.error_code = "handoff_identity_missing"
            transition(sql, row, "uncertain", "identity_missing")
            return
        target = HandoffTarget(str(row.id), attempt.room, row.operator_identity, str(row.owner_id))
        revision = row.revision
    client = None
    try:
        if provider is None:
            from livekit import api

            from xymphony_api.config import get_settings
            from xymphony_api.telephony.config import TelephonySettings
            from xymphony_api.telephony.handoff_provider import LiveKitHandoff

            base, telephony = get_settings(), TelephonySettings()
            if (
                not base.livekit_configured
                or not settings.enabled
                or (action == "invite" and not settings.supports(target.owner_id))
            ):
                raise ValueError("handoff_provider_disabled")
            client = api.LiveKitAPI(
                base.livekit_url, base.livekit_api_key, base.livekit_api_secret, failover=False
            )
            provider = LiveKitHandoff(
                client,
                settings,
                telephony.telephony_trunk_id.get_secret_value()
                if telephony.telephony_trunk_id
                else "",
                telephony.telephony_caller_id.get_secret_value()
                if telephony.telephony_caller_id
                else "",
            )
        release_evidence = None
        if action == "release":
            before_release = await provider.observe(target)
            if before_release.state in {"accepted", "joined"}:
                release_evidence = before_release.provider_id
            await provider.release(target)
            observation = await provider.observe(target)
        else:
            observation = await (
                provider.invite(target) if action == "invite" else provider.observe(target)
            )
        error = None
    except Exception:
        observation, error = None, "handoff_outcome_unknown"
    finally:
        if client:
            await client.aclose()
    with factory.begin() as sql:
        lock_scope(sql, job.project_id)
        JobLedger.assert_owner(sql, job)
        row = sql.get(HandoffRow, identifier, with_for_update=True, populate_existing=True)
        if row is None or row.revision != revision or (row.state in TERMINAL and not cleanup):
            return
        if cleanup:
            if error or observation is None or observation.state != "missing":
                raise RuntimeError("operator cleanup unconfirmed")
            row.error_code = None
            transition(sql, row, "ended", "operator_cleanup_complete")
            return
        attempt = sql.get(CallAttemptRow, row.attempt_id, populate_existing=True)
        if not attempt or attempt.state != "connected" or attempt.ended_at:
            row.error_code = "operator_cleanup_pending" if row.intent_at else row.error_code
            transition(sql, row, "ended", "call_ended")
            return
        request = sql.get(CallRequestRow, attempt.request_id, populate_existing=True)
        if request and request.cancel_requested:
            return  # The existing call orchestrator must verify termination.
        project = sql.get(ProjectRow, row.project_id)
        assert project
        current_role = sql.scalar(
            select(MembershipRow.role).where(
                MembershipRow.organization_id == project.organization_id,
                MembershipRow.user_id == row.owner_id,
            )
        )
        if current_role not in {"owner", "admin"} and action != "release":
            row.error_code = "supervisor_authority_lost"
            transition(sql, row, "uncertain", "authorization_lost")
            return
        now = datetime.now(UTC)
        if (
            observation
            and observation.state in {"accepted", "joined"}
            and not observation.provider_id
        ):
            error = "handoff_provider_identity_missing"
        if error or observation is None:
            row.error_code = error
            transition(sql, row, "uncertain", "provider_ambiguous")
        elif action == "release":
            if row.provider_accepted_at is None and release_evidence is None:
                row.error_code = "operator_release_dispatch_unresolved"
                transition(sql, row, "uncertain", "release_unconfirmed")
                return
            row.provider_id = row.provider_id or release_evidence
            row.error_code = None
            transition(
                sql,
                row,
                "released" if observation.state == "missing" else "uncertain",
                "operator_released",
            )
        elif observation.state in {"accepted", "joined"}:
            if row.provider_id and observation.provider_id != row.provider_id:
                row.error_code = "handoff_provider_identity_mismatch"
                transition(sql, row, "uncertain", "provider_ambiguous")
            else:
                row.provider_id = observation.provider_id
                row.provider_accepted_at = row.provider_accepted_at or now
                if observation.state == "joined" and row.ai_yielded_at:
                    row.human_joined_at = row.human_joined_at or now
                    if row.state != "active":
                        transition(sql, row, "active", "human_joined", kind="provider")
                elif row.state == "inviting":
                    transition(sql, row, "waiting", "provider_accepted", kind="provider")
                elif row.intent_at and now - row.intent_at > timedelta(
                    seconds=settings.join_seconds
                ):
                    row.error_code = "human_join_unconfirmed"
                    transition(sql, row, "uncertain", "join_timeout")
        elif row.state == "active" or (
            row.intent_at and now - row.intent_at > timedelta(seconds=settings.join_seconds)
        ):
            row.error_code = (
                "human_disconnected" if row.human_joined_at else "human_join_unconfirmed"
            )
            transition(sql, row, "uncertain", "human_unavailable")


def terminal_handoff_effect(sql: Session, job: JobRow) -> None:
    row = sql.get(HandoffRow, UUID(job.payload["handoff_id"]), with_for_update=True)
    if row and row.project_id == job.project_id and row.state == "ended":
        row.error_code = "operator_cleanup_failed"
        transition(sql, row, "ended", "cleanup_exhausted")
    if row and row.project_id == job.project_id and row.state in FENCED:
        row.error_code = "handoff_monitor_exhausted"
        transition(sql, row, "uncertain", "monitor_exhausted")


def recover_failure_escalations(factory: sessionmaker[Session]) -> None:
    """Opt-in threshold over actual persisted failed tool invocations, not log text."""
    threshold = HandoffSettings().tool_failure_threshold
    if threshold is None:
        return
    from xymphony_api.models import ExecutionOperationRow
    from xymphony_api.telephony.handoff import request_runtime

    with factory() as sql:
        candidates = sql.execute(
            select(CallAttemptRow.id, CallAttemptRow.project_id)
            .outerjoin(HandoffRow, HandoffRow.attempt_id == CallAttemptRow.id)
            .where(CallAttemptRow.state == "connected", HandoffRow.id.is_(None))
            .order_by(CallAttemptRow.created_at)
            .limit(100)
        ).all()
    for identifier, project in candidates:
        with factory.begin() as sql:
            lock_scope(sql, project)
            attempt = sql.get(CallAttemptRow, identifier, populate_existing=True)
            if not attempt or attempt.state != "connected":
                continue
            failures = sql.scalars(
                select(ExecutionOperationRow.id)
                .where(
                    ExecutionOperationRow.project_id == project,
                    ExecutionOperationRow.session_id == attempt.runtime_session_id,
                    ExecutionOperationRow.kind == "tool.execute",
                    ExecutionOperationRow.status == "error",
                    ExecutionOperationRow.worker_id == attempt.worker_id,
                    ExecutionOperationRow.assignment_generation == attempt.worker_generation,
                )
                .limit(threshold)
            ).all()
            if len(failures) >= threshold:
                request_runtime(sql, attempt, "runtime_failure")
