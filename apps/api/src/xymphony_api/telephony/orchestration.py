"""Short fenced transactions alternate with external SIP calls.

An expired job resumes reconciliation, never a second external dial invocation.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.contracts import AttemptCreate
from xymphony_api.claims.models import ClaimRequestRow, ClaimSessionRow
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.claims.service import ClaimService
from xymphony_api.config import Settings
from xymphony_api.errors import AppError, ConflictError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import AgentVersionRow, SessionRow
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService
from xymphony_api.telephony.config import TelephonySettings
from xymphony_api.telephony.contracts import ACTIVE, TERMINAL, transition
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow
from xymphony_api.telephony.repository import lock_scope, required
from xymphony_api.telephony.service import enqueue
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_contracts.enums import Channel
from xymphony_realtime.telephony import CallObservation, DialFailure, DialTarget, TelephonyProvider


@dataclass(frozen=True)
class Work:
    action: str
    attempt_id: UUID
    target: DialTarget


def target(attempt: CallAttemptRow, request: CallRequestRow) -> DialTarget:
    return DialTarget(str(attempt.id), attempt.room, attempt.participant, request.destination)


def set_state(request: CallRequestRow, attempt: CallAttemptRow, state: str) -> None:
    transition(attempt.state, state)
    attempt.state = state
    request.state = state
    request.revision += 1
    request.updated_at = datetime.now(UTC)


def end_business(sql: Session, attempt: CallAttemptRow, outcome: str) -> None:
    business = required(sql.get(ClaimSessionRow, attempt.claim_session_id, with_for_update=True))
    claim = required(sql.get(ClaimRequestRow, attempt.claim_id, with_for_update=True))
    runtime = required(sql.get(SessionRow, attempt.runtime_session_id, with_for_update=True))
    if business.status in {"pending", "in_progress"}:
        business.status = (
            "cancelled"
            if outcome == "cancelled"
            else ("disconnected" if attempt.connected_at else "failed")
        )
        business.revision += 1
        business.ended_at = datetime.now(UTC)
        claim.revision += 1
        claim.updated_at = business.ended_at
    runtime.livekit_room = None
    if runtime.status not in {"completed", "failed", "terminated"}:
        runtime.status = "paused"
    attempt.ended_at = datetime.now(UTC)
    from xymphony_api.telephony.handoff import (
        TERMINAL as HANDOFF_TERMINAL,
    )
    from xymphony_api.telephony.handoff import (
        transition as handoff_transition,
    )
    from xymphony_api.telephony.handoff_models import HandoffRow

    handoff = sql.scalar(
        select(HandoffRow).where(HandoffRow.attempt_id == attempt.id).with_for_update()
    )
    if handoff and handoff.state not in HANDOFF_TERMINAL:
        if handoff.intent_at:
            handoff.error_code = "operator_cleanup_pending"
        handoff_transition(sql, handoff, "ended", "call_ended")


class CallOrchestrator:
    def __init__(
        self, factory: sessionmaker[Session], config: TelephonySettings, base: Settings
    ) -> None:
        self.factory, self.config, self.base = factory, config, base

    def _defer(self, sql: Session, job: JobRow, seconds: int) -> None:
        row = JobLedger.assert_owner(sql, job)
        row.status = "queued"
        row.attempt = 0  # Successful poll; separate from external telephone attempts.
        row.available_at = sql.execute(select(func.clock_timestamp())).scalar_one() + timedelta(
            seconds=seconds
        )
        row.lease_expires_at = None

    def prepare(self, job: JobRow) -> Work | None:
        with self.factory.begin() as sql:
            # Global admission serializes concurrency and conservative cost reservations.
            sql.execute(text("SELECT pg_advisory_xact_lock(78129331)"))
            preview = required(sql.get(CallRequestRow, UUID(job.payload["request_id"])))
            authority_error = None
            try:
                ClaimRepository(sql, preview.project_id, preview.actor_id).authorize(write=True)
            except AppError:
                authority_error = "call_authority_revoked"
            JobLedger.assert_owner(sql, job)
            request = required(
                sql.get(CallRequestRow, preview.id, with_for_update=True, populate_existing=True)
            )
            if request.generation != job.payload["generation"] or request.state in TERMINAL:
                required(sql.get(JobRow, job.id)).status = "completed"
                return None
            attempt = sql.scalar(
                select(CallAttemptRow)
                .where(CallAttemptRow.request_id == request.id)
                .order_by(CallAttemptRow.number.desc())
                .limit(1)
                .with_for_update()
            )
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            if authority_error:
                request.cancel_requested = True
                request.failure_code = authority_error
            if attempt is None or (
                attempt.state in {"busy", "no_answer"} and request.state == "scheduled"
            ):
                if request.cancel_requested:
                    request.state = "cancelled"
                    required(sql.get(JobRow, job.id)).status = "completed"
                    return None
                if request.scheduled_at > now:
                    self._defer(sql, job, max(1, int((request.scheduled_at - now).total_seconds())))
                    return None
                try:
                    with sql.begin_nested():
                        self.config.require(self.base, request.destination)
                        if (
                            not self.config.telephony_calling_start_hour_utc
                            <= now.hour
                            < self.config.telephony_calling_end_hour_utc
                        ):
                            raise ConflictError(
                                "call_outside_hours", "Calling hours prohibit dispatch"
                            )
                        claim = required(
                            sql.get(ClaimRequestRow, request.claim_id, with_for_update=True)
                        )
                        ClaimService._editable(claim)
                        if request.attempt_count >= self.config.telephony_max_attempts:
                            raise ConflictError(
                                "call_attempts_exhausted", "Call attempts exhausted"
                            )
                        active = (
                            sql.scalar(
                                select(func.count())
                                .select_from(CallAttemptRow)
                                .where(CallAttemptRow.state.in_(ACTIVE))
                            )
                            or 0
                        )
                        if active >= self.config.telephony_concurrency:
                            self._defer(sql, job, 10)
                            return None
                        spent = (
                            sql.scalar(
                                select(
                                    func.coalesce(func.sum(CallAttemptRow.reserve_microunits), 0)
                                ).where(
                                    CallAttemptRow.created_at
                                    >= now.replace(hour=0, minute=0, second=0, microsecond=0)
                                )
                            )
                            or 0
                        )
                        if (
                            spent + self.config.telephony_call_reserve_microunits
                            > self.config.telephony_daily_budget_microunits
                        ):
                            raise ConflictError(
                                "call_budget_exhausted", "Daily reservation budget exceeded"
                            )
                        version = required(sql.get(AgentVersionRow, request.agent_version_id))
                        attempt_id = uuid4()
                        room = "claim-call-" + attempt_id.hex
                        prepared_runtime = SessionService(sql).create_session(
                            request.project_id,
                            SessionCreateRequest(
                                agent_id=version.agent_id,
                                agent_version_id=version.id,
                                channel=Channel.TELEPHONY,
                                livekit_room=room,
                            ),
                            created_by=None,
                        )
                        claims = ClaimService(sql, request.project_id, request.actor_id)
                        result = claims.create_attempt(
                            request.claim_id,
                            AttemptCreate(
                                expected_claim_revision=claim.revision,
                                runtime_session_id=prepared_runtime.id,
                            ),
                            "call-attempt:" + attempt_id.hex,
                        )
                        attempt = CallAttemptRow(
                            id=attempt_id,
                            request_id=request.id,
                            project_id=request.project_id,
                            claim_id=request.claim_id,
                            agent_version_id=version.id,
                            claim_session_id=required(result.claim_session).claim_session_id,
                            runtime_session_id=prepared_runtime.id,
                            number=request.attempt_count + 1,
                            room=room,
                            participant="callee-" + attempt_id.hex,
                            state="preparing",
                            reserve_microunits=self.config.telephony_call_reserve_microunits,
                        )
                        sql.add(attempt)
                        request.attempt_count += 1
                        request.state = "preparing"
                        request.revision += 1
                        request.updated_at = now
                        sql.flush()
                except AppError as exc:
                    request.state, request.failure_code = "failed", exc.code
                    request.revision += 1
                    request.updated_at = now
                    required(sql.get(JobRow, job.id)).status = "completed"
                    return None
                self._defer(sql, job, 2)
                return None
            if attempt.state in TERMINAL:
                required(sql.get(JobRow, job.id)).status = "completed"
                return None
            if attempt.state == "ending":
                return Work("terminate", attempt.id, target(attempt, request))
            if request.cancel_requested:
                if attempt.dispatch_intent_at is None:
                    set_state(request, attempt, "cancelled")
                    end_business(sql, attempt, "cancelled")
                    required(sql.get(JobRow, job.id)).status = "completed"
                    return None
                if attempt.state != "ending":
                    set_state(request, attempt, "ending")
                return Work("terminate", attempt.id, target(attempt, request))
            if attempt.dispatch_intent_at is not None:
                # Any replay after intent uses observations only, never initiate_call.
                return Work("observe", attempt.id, target(attempt, request))
            if attempt.worker_id is None or attempt.worker_generation is None:
                if (
                    now - attempt.created_at
                ).total_seconds() > self.config.telephony_readiness_seconds:
                    set_state(request, attempt, "failed")
                    attempt.failure_code = request.failure_code = "call_worker_not_ready"
                    end_business(sql, attempt, "failed")
                    required(sql.get(JobRow, job.id)).status = "completed"
                else:
                    self._defer(sql, job, 2)
                return None
            try:
                WorkerCoordinator.assert_owner(
                    sql, attempt.worker_id, attempt.runtime_session_id, attempt.worker_generation
                )
                runtime = required(
                    sql.get(SessionRow, attempt.runtime_session_id, populate_existing=True)
                )
                if runtime.status != "active" or runtime.livekit_room != attempt.room:
                    raise ConflictError("call_runtime_not_ready", "Runtime is not ready")
                self.config.require(self.base, request.destination)
            except (RuntimeError, AppError):
                set_state(request, attempt, "failed")
                attempt.failure_code = request.failure_code = "call_readiness_lost"
                end_business(sql, attempt, "failed")
                required(sql.get(JobRow, job.id)).status = "completed"
                return None
            set_state(request, attempt, "initiating")
            attempt.dispatch_intent_at = now
            return Work("dial", attempt.id, target(attempt, request))

    def settle(
        self,
        job: JobRow,
        work: Work,
        observation: CallObservation | None = None,
        failure: DialFailure | None = None,
    ) -> None:
        with self.factory.begin() as sql:
            attempt_preview = required(sql.get(CallAttemptRow, work.attempt_id))
            lock_scope(sql, attempt_preview.project_id)
            request = required(
                sql.get(CallRequestRow, attempt_preview.request_id, with_for_update=True)
            )
            attempt = required(
                sql.get(
                    CallAttemptRow, work.attempt_id, with_for_update=True, populate_existing=True
                )
            )
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            if attempt.state in TERMINAL:
                return
            if observation and observation.call_id:
                if attempt.provider_call_id and attempt.provider_call_id != observation.call_id:
                    failure, observation = DialFailure("sip_identifier_conflict"), None
                else:
                    attempt.provider_call_id = observation.call_id
                    attempt.participant_sid = observation.participant_sid or attempt.participant_sid
                    attempt.provider_full_id = observation.full_id or attempt.provider_full_id
                    attempt.carrier_call_id = observation.carrier_id or attempt.carrier_call_id
            if failure:
                state = failure.outcome
                if request.cancel_requested and state in {"busy", "no_answer", "failed"}:
                    state = "cancelled"
                attempt.failure_code = request.failure_code = failure.code
            elif observation and observation.state == "connected":
                state = "ending" if request.cancel_requested else "connected"
                attempt.connected_at = attempt.connected_at or now
            elif observation and observation.state == "dialing":
                state = "ending" if request.cancel_requested else "dialing"
            elif work.action == "terminate":
                # A delete cannot prove that a timed-out create will not appear later.
                state = (
                    ("cancelled" if request.cancel_requested else "completed")
                    if attempt.connected_at is not None
                    else "uncertain"
                )
            elif observation and observation.state in {"missing", "ended"} and attempt.connected_at:
                state = "ending"
            else:
                state = "uncertain"
            if attempt.state == "ending" and state in {"connected", "dialing"}:
                state = "ending"
            set_state(request, attempt, state)
            if state == "connected":
                business = required(
                    sql.get(ClaimSessionRow, attempt.claim_session_id, with_for_update=True)
                )
                if business.status == "pending":
                    business.status, business.started_at = "in_progress", now
                    business.revision += 1
                    claim = required(
                        sql.get(ClaimRequestRow, attempt.claim_id, with_for_update=True)
                    )
                    if claim.status not in {"completed", "cancelled"}:
                        claim.status = "in_progress"
                        claim.started_at = claim.started_at or now
                        claim.revision += 1
                        claim.updated_at = now
            if state in TERMINAL:
                end_business(sql, attempt, state)
                if (
                    state in {"busy", "no_answer"}
                    and request.retry_enabled
                    and not request.cancel_requested
                    and request.attempt_count < self.config.telephony_max_attempts
                ):
                    request.state = "scheduled"
                    request.scheduled_at = now + timedelta(
                        seconds=self.config.telephony_retry_delay_seconds
                    )
                    enqueue(sql, request, request.scheduled_at)
            elif state == "connected":
                from xymphony_api.telephony.handoff_provider import HandoffSettings

                handoff_settings = HandoffSettings()
                if (
                    handoff_settings.escalation_duration_seconds is not None
                    and attempt.connected_at
                    and (now - attempt.connected_at).total_seconds()
                    >= handoff_settings.escalation_duration_seconds
                ):
                    from xymphony_api.telephony.handoff import request_runtime

                    request_runtime(sql, attempt, "policy_threshold")
                try:
                    if attempt.worker_id is None or attempt.worker_generation is None:
                        raise RuntimeError("worker missing")
                    from xymphony_api.telephony.handoff_jobs import yield_requested

                    if not yield_requested(sql, attempt.runtime_session_id):
                        WorkerCoordinator.assert_owner(
                            sql,
                            attempt.worker_id,
                            attempt.runtime_session_id,
                            attempt.worker_generation,
                        )
                    if (
                        attempt.connected_at
                        and (now - attempt.connected_at).total_seconds()
                        >= self.config.telephony_max_duration_seconds
                    ):
                        raise RuntimeError("duration limit")
                except RuntimeError:
                    request.cancel_requested = True
                    request.failure_code = "call_worker_or_duration_limit"
            # A late response remains useful evidence even if its job lease was lost.
            # It cannot dial. Schedule another observation/cleanup through the ledger.
            if request.state not in TERMINAL:
                enqueue(sql, request, now + timedelta(seconds=5 if state != "uncertain" else 30))
            current = required(sql.get(JobRow, job.id, with_for_update=True))
            if current.generation == job.generation and current.worker_id == job.worker_id:
                current.status, current.finished_at = "completed", now

    async def execute(self, job: JobRow, provider: TelephonyProvider) -> None:
        import asyncio

        work = await asyncio.to_thread(self.prepare, job)
        if work is None:
            return
        await self.perform(job, work, provider)

    def preflight(self, job: JobRow, work: Work) -> None:
        """Last local check before the sole external dial invocation."""
        with self.factory.begin() as sql:
            preview = required(sql.get(CallAttemptRow, work.attempt_id))
            lock_scope(sql, preview.project_id)
            JobLedger.assert_owner(sql, job)
            request = required(sql.get(CallRequestRow, preview.request_id, with_for_update=True))
            attempt = required(sql.get(CallAttemptRow, work.attempt_id, populate_existing=True))
            if request.cancel_requested:
                raise DialFailure("call_cancelled_before_provider", "cancelled")
            if request.generation != job.payload["generation"] or attempt.state != "initiating":
                raise DialFailure("call_dispatch_fence_lost")
            try:
                ClaimRepository(sql, request.project_id, request.actor_id).authorize(write=True)
                self.config.require(self.base, request.destination)
                now = sql.execute(select(func.clock_timestamp())).scalar_one()
                if (
                    not self.config.telephony_calling_start_hour_utc
                    <= now.hour
                    < self.config.telephony_calling_end_hour_utc
                ):
                    raise RuntimeError("outside calling window")
                WorkerCoordinator.assert_owner(
                    sql,
                    required(attempt.worker_id),
                    attempt.runtime_session_id,
                    required(attempt.worker_generation),
                )
            except (AppError, RuntimeError):
                raise DialFailure("call_preflight_denied", "failed") from None

    async def perform(self, job: JobRow, work: Work, provider: TelephonyProvider) -> None:
        import asyncio

        try:
            if work.action == "dial":
                await asyncio.to_thread(self.preflight, job, work)
                result = await provider.initiate_call(work.target)
            elif work.action == "terminate":
                await provider.terminate_call(work.target)
                result = None
            else:
                result = await provider.get_call_status(work.target)
            await asyncio.to_thread(self.settle, job, work, result)
        except DialFailure as failure:
            await asyncio.to_thread(self.settle, job, work, None, failure)
