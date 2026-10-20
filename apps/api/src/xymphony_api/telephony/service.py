"""Authorized call commands. Units of work are owned by callers, never providers."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.claims.runtime_adapter import TOOL_NAME
from xymphony_api.claims.service import ClaimService, digest
from xymphony_api.config import Settings
from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.job_models import JobRow
from xymphony_api.models import AgentVersionRow, ProjectRow
from xymphony_api.telephony.config import TelephonySettings
from xymphony_api.telephony.contracts import (
    TERMINAL,
    CallAction,
    CallCreate,
    CallReschedule,
    CallState,
    CallView,
)
from xymphony_api.telephony.models import CallAttemptRow, CallCommandRow, CallRequestRow
from xymphony_api.telephony.repository import required


def enqueue(sql: Session, request: CallRequestRow, at: datetime | None = None) -> None:
    due = at or datetime.now(UTC)
    pending = sql.scalar(
        select(JobRow)
        .where(
            JobRow.kind == "claim_call",
            JobRow.status == "queued",
            JobRow.payload["request_id"].astext == str(request.id),
            JobRow.payload["generation"].astext == str(request.generation),
        )
        .with_for_update()
    )
    if pending is not None:
        pending.available_at = min(pending.available_at, due)
        return
    project = required(sql.get(ProjectRow, request.project_id))
    sql.add(
        JobRow(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=request.project_id,
            kind="claim_call",
            payload={"request_id": str(request.id), "generation": request.generation},
            max_attempts=3,
            available_at=due,
        )
    )


class CallService:
    def __init__(
        self,
        sql: Session,
        project_id: UUID,
        actor_id: UUID,
        settings: TelephonySettings,
        base: Settings,
    ) -> None:
        self.sql, self.project_id, self.actor_id = sql, project_id, actor_id
        self.settings, self.base = settings, base
        self.claims = ClaimService(sql, project_id, actor_id)

    def request(self, claim_id: UUID, request_id: UUID, *, write: bool = False) -> CallRequestRow:
        self.claims.repo.authorize(write=write)
        query = select(CallRequestRow).where(
            CallRequestRow.id == request_id,
            CallRequestRow.project_id == self.project_id,
            CallRequestRow.claim_id == claim_id,
        )
        if write:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = self.sql.scalar(query)
        if row is None:
            raise NotFoundError("Call request not found")
        return row

    def view(self, row: CallRequestRow) -> CallView:
        claim = self.claims.repo.claim(row.claim_id)
        legs = self.sql.scalars(
            select(CallAttemptRow)
            .where(CallAttemptRow.request_id == row.id)
            .order_by(CallAttemptRow.number)
        ).all()
        return CallView(
            call_request_id=row.id,
            claim_id=row.claim_id,
            claim_reference=claim.reference,
            agent_version_id=row.agent_version_id,
            state=CallState(row.state),
            revision=row.revision,
            scheduled_at=row.scheduled_at,
            timezone=row.timezone,
            attempt_count=row.attempt_count,
            cancellation_requested=row.cancel_requested,
            failure_code=row.failure_code,
            attempts=tuple(
                {
                    "call_attempt_id": str(a.id),
                    "claim_session_id": str(a.claim_session_id),
                    "runtime_session_id": str(a.runtime_session_id),
                    "number": a.number,
                    "state": a.state,
                    "failure_code": a.failure_code,
                    "provider_call_id": a.provider_call_id,
                }
                for a in legs
            ),
        )

    def _command(
        self, key: str, action: str, fingerprint: str, request_id: UUID, reason: str
    ) -> bool:
        if not 1 <= len(key) <= 128 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ConflictError("call_invalid_key", "Invalid idempotency key")
        previous = self.sql.scalar(
            select(CallCommandRow).where(
                CallCommandRow.project_id == self.project_id, CallCommandRow.request_key == key
            )
        )
        if previous:
            if previous.input_hash != fingerprint or previous.request_id != request_id:
                raise ConflictError("call_idempotency_conflict", "Request key has different input")
            return True
        self.sql.add(
            CallCommandRow(
                id=uuid4(),
                project_id=self.project_id,
                request_id=request_id,
                actor_id=self.actor_id,
                request_key=key,
                input_hash=fingerprint,
                action=action,
                reason=reason,
            )
        )
        return False

    def create(self, claim_id: UUID, body: CallCreate, key: str) -> CallView:
        self.claims.repo.authorize(write=True)
        fingerprint = digest(
            {
                "actor": str(self.actor_id),
                "claim": str(claim_id),
                "body": body.model_dump(mode="json"),
            }
        )
        old = self.sql.scalar(
            select(CallRequestRow).where(
                CallRequestRow.project_id == self.project_id, CallRequestRow.request_key == key
            )
        )
        if old:
            if old.input_hash != fingerprint:
                raise ConflictError("call_idempotency_conflict", "Request key has different input")
            return self.view(old)
        claim = self.claims.repo.claim(claim_id, lock=True)
        self.claims._editable(claim)
        if claim.revision != body.expected_claim_revision:
            self.claims._conflict(claim)
        self.settings.require(self.base, claim.contact_phone)
        if body.scheduled_at and body.scheduled_at <= datetime.now(UTC):
            raise ConflictError("call_schedule_in_past", "Choose a future instant")
        version = self.sql.get(AgentVersionRow, body.agent_version_id)
        if (
            version is None
            or version.project_id != self.project_id
            or version.status != "published"
            or not any(
                b.get("tool_name") == TOOL_NAME and b.get("enabled", True) for b in version.tools
            )
        ):
            raise ConflictError(
                "call_version_unavailable", "Published claim-capable version required"
            )
        if self.sql.scalar(
            select(CallRequestRow.id).where(
                CallRequestRow.claim_id == claim_id, CallRequestRow.state.not_in(TERMINAL)
            )
        ):
            raise ConflictError(
                "call_already_active", "This claim already has an active call request"
            )
        row = CallRequestRow(
            id=uuid4(),
            project_id=self.project_id,
            claim_id=claim_id,
            agent_version_id=version.id,
            actor_id=self.actor_id,
            destination=claim.contact_phone,
            request_key=key,
            input_hash=fingerprint,
            consent_reference=body.consent_reference,
            reason=body.reason,
            retry_enabled=body.retry_enabled,
            state="scheduled" if body.scheduled_at else "queued",
            revision=1,
            generation=1,
            attempt_count=0,
            cancel_requested=False,
            scheduled_at=body.scheduled_at or datetime.now(UTC),
            timezone=body.timezone or "UTC",
        )
        self.sql.add(row)
        self.sql.flush()
        self._command(key, "created", fingerprint, row.id, body.reason)
        enqueue(self.sql, row, row.scheduled_at)
        self.sql.flush()
        return self.view(row)

    def cancel(self, claim_id: UUID, request_id: UUID, body: CallAction, key: str) -> CallView:
        row = self.request(claim_id, request_id, write=True)
        fingerprint = digest(
            {"actor": str(self.actor_id), "action": "cancel", "body": body.model_dump(mode="json")}
        )
        if self._command(key, "cancelled", fingerprint, row.id, body.reason):
            return self.view(row)
        if row.revision != body.expected_revision:
            raise ConflictError("call_revision_conflict", "Reload the call request")
        if row.state in TERMINAL:
            raise ConflictError("call_terminal", "Call request has ended")
        row.cancel_requested = True
        row.cancelled_by, row.cancellation_reason = self.actor_id, body.reason
        row.revision += 1
        row.updated_at = datetime.now(UTC)
        if row.attempt_count == 0:
            row.state = "cancelled"
        # Wake cleanup independently of a potentially blocked dial operation.
        enqueue(self.sql, row)
        self.sql.flush()
        return self.view(row)

    def reschedule(
        self, claim_id: UUID, request_id: UUID, body: CallReschedule, key: str
    ) -> CallView:
        row = self.request(claim_id, request_id, write=True)
        fingerprint = digest(
            {
                "actor": str(self.actor_id),
                "action": "reschedule",
                "body": body.model_dump(mode="json"),
            }
        )
        if self._command(key, "rescheduled", fingerprint, row.id, body.reason):
            return self.view(row)
        if row.revision != body.expected_revision:
            raise ConflictError("call_revision_conflict", "Reload the call request")
        if row.state not in {"queued", "scheduled"} or row.attempt_count:
            raise ConflictError(
                "call_reschedule_denied", "Only an undialed request can be rescheduled"
            )
        if body.scheduled_at <= datetime.now(UTC):
            raise ConflictError("call_schedule_in_past", "Choose a future instant")
        row.generation += 1
        row.revision += 1
        row.state = "scheduled"
        row.scheduled_at, row.timezone = body.scheduled_at, body.timezone
        row.updated_at = datetime.now(UTC)
        enqueue(self.sql, row, row.scheduled_at)
        self.sql.flush()
        return self.view(row)
