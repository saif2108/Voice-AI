"""Scoped human escalation commands and runtime fences on existing call attempts."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.claims.call_history import CallHistory
from xymphony_api.claims.contracts import Contract, FormView
from xymphony_api.claims.events import append_change
from xymphony_api.claims.media_contracts import MediaView
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.service import digest
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.job_models import JobRow
from xymphony_api.models import MembershipRow, ProjectRow, SessionRow
from xymphony_api.telephony.handoff_models import HandoffAuditRow, HandoffRow
from xymphony_api.telephony.handoff_provider import HandoffSettings
from xymphony_api.telephony.models import CallAttemptRow, CallRequestRow

TERMINAL = {"released", "rejected", "cancelled", "expired", "failed", "unavailable", "ended"}
FENCED = {"preparing", "inviting", "waiting", "active", "releasing", "uncertain"}
TRANSITIONS = {
    "pending": {"accepted", "rejected", "cancelled", "expired", "ended"},
    "accepted": {"preparing", "rejected", "cancelled", "expired", "unavailable", "ended"},
    "preparing": {"inviting", "failed", "ended", "uncertain"},
    "inviting": {"waiting", "active", "uncertain", "ended"},
    "waiting": {"active", "uncertain", "ended", "releasing"},
    "active": {"releasing", "uncertain", "ended"},
    "uncertain": {"active", "releasing", "released", "ended"},
    "releasing": {"released", "uncertain", "ended"},
}


class HandoffCommand(Contract):
    action: Literal[
        "request", "accept", "reject", "cancel", "start", "reconcile", "release", "end_call"
    ]
    expected_revision: int = Field(strict=True, ge=0)
    reason: Literal[
        "operator_request",
        "customer_request",
        "agent_request",
        "runtime_failure",
        "policy_threshold",
        "unavailable",
        "follow_up",
        "resolved",
    ]


class HandoffView(BaseModel):
    id: UUID
    attempt_id: UUID
    request_id: UUID
    claim_id: UUID
    claim_session_id: UUID
    runtime_session_id: UUID
    claim_reference: str
    call_state: str
    state: str
    revision: int
    source: str
    owner_id: UUID | None
    error_code: str | None
    created_at: datetime
    expires_at: datetime
    provider_accepted_at: datetime | None
    human_joined_at: datetime | None
    ai_yielded_at: datetime | None
    can_start: bool
    return_to_ai: Literal[False] = False


class HandoffAuditView(BaseModel):
    action: str
    reason: str
    actor_kind: str
    actor_id: UUID | None
    at: datetime


class PendingToolView(BaseModel):
    tool_name: str
    status: str
    side_effect: str


class HandoffContext(BaseModel):
    handoff: HandoffView
    provenance: Literal["persisted_claim_form"]
    claim_status: str
    form: FormView
    media: MediaView
    outstanding_tools: list[PendingToolView]
    generated_summary: None = None
    return_to_ai: str
    history: list[HandoffAuditView]


def transition(
    sql: Session,
    row: HandoffRow,
    state: str,
    reason: str,
    *,
    actor: UUID | None = None,
    kind: str = "worker",
) -> None:
    if state != row.state and state not in TRANSITIONS.get(row.state, set()):
        raise ConflictError(
            "handoff_transition_invalid", "This handoff transition is not permitted"
        )
    row.state, row.revision, row.updated_at = state, row.revision + 1, datetime.now(UTC)
    sql.add(
        HandoffAuditRow(
            handoff_id=row.id,
            project_id=row.project_id,
            actor_id=actor,
            actor_kind=kind,
            request_key=uuid4().hex,
            input_hash=digest({"state": state}),
            action=state,
            reason=reason,
            result={"revision": row.revision, "state": state},
        )
    )
    append_change(sql, row.claim_id, row.project_id, category="handoff")


def enqueue(sql: Session, row: HandoffRow) -> None:
    if sql.scalar(
        select(JobRow.id).where(
            JobRow.kind == "claim_handoff",
            JobRow.project_id == row.project_id,
            JobRow.payload["handoff_id"].astext == str(row.id),
            JobRow.status.in_(("queued", "running")),
        )
    ):
        return
    project = sql.get(ProjectRow, row.project_id)
    assert project
    sql.add(
        JobRow(
            project_id=row.project_id,
            organization_id=project.organization_id,
            kind="claim_handoff",
            payload={"handoff_id": str(row.id)},
            max_attempts=3,
        )
    )


def assert_ai_control(sql: Session, session: UUID) -> None:
    row = sql.scalar(
        select(HandoffRow)
        .join(CallAttemptRow, CallAttemptRow.id == HandoffRow.attempt_id)
        .where(CallAttemptRow.runtime_session_id == session)
    )
    if row and (row.operator_identity is not None or row.ai_yielded_at is not None):
        raise ConflictError("human_control_requested", "AI control is fenced for human handoff")


def request_runtime(sql: Session, attempt: CallAttemptRow, source: str) -> HandoffRow:
    """Caller holds the same org/runtime fence used by claim proposals."""
    row = sql.scalar(select(HandoffRow).where(HandoffRow.attempt_id == attempt.id))
    if row:
        return row
    if source not in {
        "customer_request",
        "agent_request",
        "runtime_failure",
        "policy_threshold",
        "operator_request",
    }:
        raise AppError(
            code="escalation_source_invalid",
            message="Choose a supported escalation source",
            status_code=422,
        )
    if attempt.state != "connected" or attempt.ended_at is not None:
        raise ConflictError("call_inactive", "Only an active call can request human assistance")
    row = HandoffRow(
        id=uuid4(),
        attempt_id=attempt.id,
        project_id=attempt.project_id,
        claim_id=attempt.claim_id,
        source=source,
        expires_at=datetime.now(UTC) + timedelta(seconds=HandoffSettings().wait_seconds),
    )
    sql.add(row)
    sql.flush()
    transition(
        sql, row, "pending", source, kind="runtime" if source != "operator_request" else "staff"
    )
    return row


class Handoffs:
    def __init__(
        self, sql: Session, project: UUID, actor: UUID, settings: HandoffSettings | None = None
    ):
        self.sql, self.project, self.actor = sql, project, actor
        self.settings = settings or HandoffSettings()
        from xymphony_api.config import get_settings
        from xymphony_api.telephony.config import TelephonySettings

        base, telephony = get_settings(), TelephonySettings()
        self.configured = settings is not None or bool(
            base.livekit_configured
            and telephony.telephony_enabled
            and telephony.telephony_trunk_id
            and telephony.telephony_caller_id
        )
        self.history = CallHistory(sql, project, actor)

    def authorize(self, write: bool = False) -> None:
        self.history.authorize(supervisor=True, write=write)

    def view(self, row: HandoffRow) -> HandoffView:
        attempt = self.sql.get(CallAttemptRow, row.attempt_id)
        claim = self.sql.get(ClaimRequestRow, row.claim_id)
        assert attempt and claim
        return HandoffView(
            id=row.id,
            attempt_id=attempt.id,
            request_id=attempt.request_id,
            claim_id=claim.id,
            claim_session_id=attempt.claim_session_id,
            runtime_session_id=attempt.runtime_session_id,
            claim_reference=claim.reference,
            call_state=attempt.state,
            state=row.state,
            revision=row.revision,
            source=row.source,
            owner_id=row.owner_id,
            error_code=row.error_code,
            created_at=row.created_at,
            expires_at=row.expires_at,
            provider_accepted_at=row.provider_accepted_at,
            human_joined_at=row.human_joined_at,
            ai_yielded_at=row.ai_yielded_at,
            can_start=self.configured
            and self.settings.supports(row.owner_id)
            and row.owner_id == self.actor
            and row.state == "accepted",
        )

    def queue(self, state: str | None, limit: int, offset: int) -> list[HandoffView]:
        self.authorize()
        query = select(HandoffRow).where(HandoffRow.project_id == self.project)
        if state:
            query = query.where(HandoffRow.state == state)
        return [
            self.view(r)
            for r in self.sql.scalars(
                query.order_by(HandoffRow.created_at.desc(), HandoffRow.id)
                .limit(limit)
                .offset(offset)
            )
        ]

    def get(self, identifier: UUID, *, lock: bool = False) -> HandoffRow:
        self.authorize(lock)
        row = self.sql.scalar(
            select(HandoffRow).where(
                HandoffRow.id == identifier, HandoffRow.project_id == self.project
            )
        )
        if row is None:
            raise NotFoundError("Handoff not found")
        if lock:
            attempt = self.sql.get(CallAttemptRow, row.attempt_id)
            assert attempt
            self.sql.get(
                CallRequestRow,
                attempt.request_id,
                with_for_update=True,
            )
            row = self.sql.get(HandoffRow, identifier, with_for_update=True, populate_existing=True)
            assert row
        return row

    def command(self, claim: UUID, attempt_id: UUID, body: HandoffCommand, key: str) -> HandoffView:
        self.authorize(True)
        attempt = self.history.attempt(claim, attempt_id)
        request = self.sql.get(
            CallRequestRow, attempt.request_id, with_for_update=True, populate_existing=True
        )
        assert request
        hashed = digest(
            {"actor": str(self.actor), "attempt": str(attempt_id), **body.model_dump(mode="json")}
        )
        previous = self.sql.scalar(
            select(HandoffAuditRow).where(
                HandoffAuditRow.project_id == self.project, HandoffAuditRow.request_key == key
            )
        )
        if previous:
            if previous.input_hash != hashed or previous.actor_id != self.actor:
                raise ConflictError("idempotency_conflict", "Request key has different input")
            return HandoffView.model_validate(previous.result)
        row = self.sql.scalar(
            select(HandoffRow).where(HandoffRow.attempt_id == attempt_id).with_for_update()
        )
        if body.action == "request":
            row = row or request_runtime(self.sql, attempt, body.reason)
        else:
            if row is None:
                raise NotFoundError("Handoff not found")
            if row.revision != body.expected_revision:
                raise ConflictError(
                    "handoff_revision_conflict", "Handoff changed; refresh before acting"
                )
            if (
                attempt.state != "connected"
                or attempt.ended_at is not None
                or request.cancel_requested
            ):
                raise ConflictError("call_inactive", "Call is no longer eligible for handoff")
            if row.state in {"pending", "accepted"} and row.expires_at <= datetime.now(UTC):
                raise ConflictError("handoff_expired", "Handoff has expired")
            if body.action == "accept":
                if row.state != "pending" or row.owner_id:
                    raise ConflictError("handoff_owned", "Handoff already has an owner")
                row.owner_id = self.actor
                transition(self.sql, row, "accepted", body.reason, actor=self.actor, kind="staff")
            else:
                if row.owner_id and row.owner_id != self.actor:
                    project = self.sql.get(ProjectRow, self.project)
                    assert project
                    owner_role = self.sql.scalar(
                        select(MembershipRow.role).where(
                            MembershipRow.organization_id == project.organization_id,
                            MembershipRow.user_id == row.owner_id,
                        )
                    )
                    if owner_role in {"owner", "admin"} or body.action not in {
                        "release",
                        "reconcile",
                        "end_call",
                    }:
                        raise ConflictError("handoff_owned", "Only the owning supervisor may act")
                if body.action == "start":
                    if not self.configured or not self.settings.supports(self.actor):
                        raise AppError(
                            code="handoff_unavailable",
                            message=(
                                "Operator join is disabled or this supervisor "
                                "has no approved destination"
                            ),
                            status_code=503,
                        )
                    runtime = self.sql.get(
                        SessionRow, attempt.runtime_session_id, with_for_update=True
                    )
                    if runtime is None or (
                        runtime.status != "active"
                        and not (runtime.status == "paused" and row.ai_yielded_at)
                    ):
                        raise ConflictError("runtime_unavailable", "AI runtime is not active")
                    row.expires_at = datetime.now(UTC) + timedelta(
                        seconds=self.settings.join_seconds
                    )
                    row.operator_identity = "handoff-" + row.id.hex
                    transition(
                        self.sql, row, "preparing", body.reason, actor=self.actor, kind="staff"
                    )
                    enqueue(self.sql, row)
                elif body.action == "reconcile":
                    if row.state not in FENCED:
                        raise ConflictError("handoff_inactive", "No handoff operation to reconcile")
                    enqueue(self.sql, row)
                elif body.action == "end_call":
                    if not row.owner_id or row.state not in FENCED | {"released"}:
                        raise ConflictError(
                            "handoff_owned", "Only the active owner can end this call"
                        )
                    from xymphony_api.config import get_settings
                    from xymphony_api.telephony.config import TelephonySettings
                    from xymphony_api.telephony.contracts import CallAction
                    from xymphony_api.telephony.service import CallService

                    CallService(
                        self.sql, self.project, self.actor, TelephonySettings(), get_settings()
                    ).cancel(
                        claim,
                        request.id,
                        CallAction(
                            expected_revision=request.revision, reason="supervisor_handoff_end"
                        ),
                        "handoff-end:" + digest({"key": key}),
                    )
                    row.error_code = "call_end_requested"
                    transition(
                        self.sql, row, row.state, "end_requested", actor=self.actor, kind="staff"
                    )
                elif body.action == "release":
                    row.release_requested_at = row.release_requested_at or datetime.now(UTC)
                    transition(
                        self.sql, row, "releasing", body.reason, actor=self.actor, kind="staff"
                    )
                    enqueue(self.sql, row)
                else:
                    transition(
                        self.sql,
                        row,
                        "rejected" if body.action == "reject" else "cancelled",
                        body.reason,
                        actor=self.actor,
                        kind="staff",
                    )
        result = self.view(row)
        self.sql.add(
            HandoffAuditRow(
                handoff_id=row.id,
                project_id=self.project,
                actor_id=self.actor,
                actor_kind="staff",
                request_key=key,
                input_hash=hashed,
                action=body.action,
                reason=body.reason,
                result=result.model_dump(mode="json"),
            )
        )
        return result

    def context(self, identifier: UUID) -> dict[str, Any]:
        row = self.get(identifier)
        snapshot = self.history.sql.get(ClaimRequestRow, row.claim_id)
        from xymphony_api.claims.media_models import CallMediaRow
        from xymphony_api.claims.service import ClaimService
        from xymphony_api.execution_models import ExecutionBudgetRow, ToolInvocationRow

        form = ClaimService(self.sql, self.project, self.actor).get(row.claim_id).form
        attempt = self.sql.get(CallAttemptRow, row.attempt_id)
        assert attempt
        outstanding = self.sql.scalars(
            select(ToolInvocationRow)
            .join(ExecutionBudgetRow)
            .where(
                ExecutionBudgetRow.project_id == self.project,
                ExecutionBudgetRow.session_id == attempt.runtime_session_id,
                ToolInvocationRow.status.in_(("not_dispatched", "running", "unknown", "uncertain")),
            )
            .limit(50)
        ).all()
        return {
            "handoff": self.view(row).model_dump(mode="json"),
            "provenance": "persisted_claim_form",
            "claim_status": snapshot.status if snapshot else None,
            "form": form.model_dump(mode="json"),
            "media": self.history.media_view(self.sql.get(CallMediaRow, row.attempt_id)),
            "outstanding_tools": [
                {
                    "tool_name": item.tool_name,
                    "status": item.status,
                    "side_effect": item.side_effect,
                }
                for item in outstanding
            ],
            "generated_summary": None,
            "return_to_ai": "unsupported; AI stays fenced after yield",
            "history": [
                {
                    "action": a.action,
                    "reason": a.reason,
                    "actor_kind": a.actor_kind,
                    "actor_id": str(a.actor_id) if a.actor_id else None,
                    "at": a.created_at.isoformat(),
                }
                for a in self.sql.scalars(
                    select(HandoffAuditRow)
                    .where(HandoffAuditRow.handoff_id == row.id)
                    .order_by(HandoffAuditRow.created_at)
                    .limit(100)
                )
            ],
        }
