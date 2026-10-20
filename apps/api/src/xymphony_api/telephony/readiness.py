from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.errors import ConflictError
from xymphony_api.models import SessionRow
from xymphony_api.telephony.contracts import TERMINAL
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow
from xymphony_api.telephony.repository import lock_scope, required
from xymphony_api.worker_coordination import WorkerCoordinator


def call_binding(sql: Session, session_id: UUID) -> CallAttemptRow | None:
    return sql.scalar(select(CallAttemptRow).where(CallAttemptRow.runtime_session_id == session_id))


def acknowledge_ready(
    sql: Session, session_id: UUID, worker_id: UUID, generation: int, room: str
) -> None:
    preview = call_binding(sql, session_id)
    if preview is None:
        raise ConflictError("call_binding_missing", "Telephone session requires a call binding")
    lock_scope(sql, preview.project_id)
    request = required(sql.get(CallRequestRow, preview.request_id, with_for_update=True))
    WorkerCoordinator.assert_owner(sql, worker_id, session_id, generation)
    attempt = required(
        sql.get(CallAttemptRow, preview.id, with_for_update=True, populate_existing=True)
    )
    runtime = required(
        sql.get(SessionRow, session_id, with_for_update=True, populate_existing=True)
    )
    if (
        request.cancel_requested
        or request.state in TERMINAL
        or attempt.state in TERMINAL
        or runtime.status != "active"
        or room != attempt.room
        or runtime.livekit_room != room
    ):
        raise ConflictError("call_readiness_rejected", "Call is no longer eligible for readiness")
    attempt.worker_id, attempt.worker_generation = worker_id, generation
    if attempt.dispatch_intent_at is None:
        from xymphony_api.telephony.orchestration import set_state

        set_state(request, attempt, "ready")


def claim_greeting(sql: Session, session_id: UUID, worker_id: UUID, generation: int) -> bool:
    from sqlalchemy.dialects.postgresql import insert

    from xymphony_api.telephony.models import CallEventRow

    preview = call_binding(sql, session_id)
    if preview is None:
        return False
    lock_scope(sql, preview.project_id)
    request = required(sql.get(CallRequestRow, preview.request_id, with_for_update=True))
    WorkerCoordinator.assert_owner(sql, worker_id, session_id, generation)
    if request.cancel_requested or request.state != "connected":
        return False
    return (
        sql.scalar(
            insert(CallEventRow)
            .values(
                id="greeting:" + str(preview.id),
                attempt_id=preview.id,
                kind="greeting_started",
            )
            .on_conflict_do_nothing()
            .returning(CallEventRow.id)
        )
        is not None
    )


def runtime_failed(sql: Session, session_id: UUID, worker_id: UUID, generation: int) -> None:
    from xymphony_api.telephony.service import enqueue

    binding = call_binding(sql, session_id)
    if binding is None:
        return
    lock_scope(sql, binding.project_id)
    request = required(sql.get(CallRequestRow, binding.request_id, with_for_update=True))
    WorkerCoordinator.assert_owner(sql, worker_id, session_id, generation)
    from xymphony_api.telephony.handoff_provider import HandoffSettings

    if HandoffSettings().enabled and binding.state == "connected":
        from xymphony_api.telephony.handoff import request_runtime

        request_runtime(sql, binding, "runtime_failure")
        return
    if request.state not in TERMINAL:
        request.cancel_requested = True
        request.failure_code = "call_runtime_failed"
        request.revision += 1
        enqueue(sql, request)
