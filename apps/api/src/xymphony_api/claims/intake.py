"""Customer browser intake on the existing claim/session/receipt aggregates.

No carrier, provider call, or external submission happens in this module.
Callers own the transaction; the customer repository serializes aggregate writes.
"""

from typing import Any, Literal
from uuid import UUID, uuid5

from pydantic import field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import (
    AccessGrantRow,
    CustomerOperationRow,
    CustomerSessionRow,
)
from xymphony_api.claims.contracts import (
    AttemptCreate,
    AttemptStatus,
    ClaimStatus,
    ClaimTransition,
    Contract,
    utcnow,
)
from xymphony_api.claims.customer_access import CustomerClaimService, denied
from xymphony_api.claims.events import append_change
from xymphony_api.claims.models import ClaimOperationRow, ClaimRequestRow, ClaimSessionRow
from xymphony_api.claims.review import ConfirmReview, ReviewService
from xymphony_api.claims.review_models import ReviewOperationRow
from xymphony_api.claims.service import digest
from xymphony_api.errors import AppError, ConflictError
from xymphony_api.models import (
    AgentVersionRow,
    MembershipRow,
    SessionRow,
    TurnReceiptRow,
    WorkerAssignmentRow,
)
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService
from xymphony_contracts.enums import SessionStatus


class SubmitIntake(ConfirmReview):
    authorize_submission: Literal[True]

    @field_validator("authorize_submission", mode="before")
    @classmethod
    def explicit_authorization(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("Explicit submission authorization is required")
        return True


class NewConversation(Contract):
    request_id: UUID
    previous_session_id: UUID
    authorize_new_conversation: Literal[True]

    @field_validator("authorize_new_conversation", mode="before")
    @classmethod
    def explicit_authorization(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("Explicit new conversation authorization is required")
        return True


def voice_receipt(sql: Session, runtime_id: UUID) -> CustomerOperationRow | None:
    return sql.scalar(
        select(CustomerOperationRow)
        .where(
            CustomerOperationRow.result["kind"].as_string() == "browser_intake",
            CustomerOperationRow.result["runtime_session_id"].as_string() == str(runtime_id),
        )
        .order_by(CustomerOperationRow.created_at.desc())
        .limit(1)
    )


def customer_voice_runtime_ids(
    sql: Session, customer_session_id: UUID, claim_id: UUID, project_id: UUID
) -> list[UUID]:
    """Return only runtimes explicitly issued to this customer session and claim."""
    receipts = sql.scalars(
        select(CustomerOperationRow)
        .where(
            CustomerOperationRow.customer_session_id == customer_session_id,
            CustomerOperationRow.claim_id == claim_id,
            CustomerOperationRow.project_id == project_id,
            CustomerOperationRow.result["kind"].as_string() == "browser_intake",
            ~CustomerOperationRow.request_key.like("browser-recover:%"),
        )
        .order_by(CustomerOperationRow.created_at.desc())
        .limit(128)
    ).all()
    result: list[UUID] = []
    seen: set[UUID] = set()
    for receipt in receipts:
        try:
            runtime_id = UUID(receipt.result["runtime_session_id"])
        except (KeyError, TypeError, ValueError):
            continue
        if runtime_id not in seen:
            result.append(runtime_id)
            seen.add(runtime_id)
    return result


def customer_voice_valid(sql: Session, runtime_id: UUID) -> bool:
    """Staff rooms have no customer binding. Customer rooms require a live grant."""
    receipt = voice_receipt(sql, runtime_id)
    if receipt is None:
        return True
    customer = sql.get(CustomerSessionRow, receipt.customer_session_id)
    grant = sql.get(AccessGrantRow, customer.grant_id) if customer else None
    now = sql.scalar(select(func.clock_timestamp()))
    return bool(
        customer
        and grant
        and now
        and not customer.revoked_at
        and not grant.revoked_at
        and customer.expires_at > now
        and grant.expires_at > now
        and customer.generation == grant.generation
        and customer.claim_id == grant.claim_id == receipt.claim_id
        and customer.project_id == grant.project_id == receipt.project_id
    )


def submission(sql: Session, claim_id: UUID) -> dict[str, Any] | None:
    row = sql.scalar(
        select(ReviewOperationRow)
        .where(
            ReviewOperationRow.claim_id == claim_id,
            ReviewOperationRow.result["kind"].as_string() == "intake_submission",
        )
        .order_by(ReviewOperationRow.created_at.desc())
        .limit(1)
    )
    return row.result if row else None


def voice_settling(sql: Session, claim_id: UUID) -> bool:
    return (
        sql.scalar(
            select(WorkerAssignmentRow.session_id)
            .join(
                ClaimSessionRow,
                ClaimSessionRow.runtime_session_id == WorkerAssignmentRow.session_id,
            )
            .where(
                ClaimSessionRow.claim_id == claim_id,
                WorkerAssignmentRow.lease_expires_at > func.clock_timestamp(),
            )
            .limit(1)
        )
        is not None
    )


def recovered_attempt_failure(
    sql: Session, claim_id: UUID, project_id: UUID, runtime_session_id: UUID
) -> bool:
    """Return true only for an attempt with the durable recovery audit receipt."""
    attempt = sql.scalar(
        select(ClaimSessionRow).where(
            ClaimSessionRow.claim_id == claim_id,
            ClaimSessionRow.project_id == project_id,
            ClaimSessionRow.runtime_session_id == runtime_session_id,
            ClaimSessionRow.status == AttemptStatus.FAILED.value,
        )
    )
    if attempt is None:
        return False
    operations = sql.scalars(
        select(ClaimOperationRow).where(
            ClaimOperationRow.claim_id == claim_id,
            ClaimOperationRow.project_id == project_id,
            ClaimOperationRow.action == "attempt_failure_recovered",
        )
    ).all()
    return any(
        (change := row.result.get("operation", {}).get("change", {})).get(
            "claim_session_id"
        )
        == str(attempt.id)
        and change.get("runtime_session_id") == str(runtime_session_id)
        and change.get("recovery", {}).get("failure_code") == "context_budget_exceeded"
        for row in operations
    )


def assert_claim_runtime_idle(sql: Session, claim_id: UUID, project_id: UUID) -> None:
    """Keep intake closed while any attempt, resumable runtime, or lease is live."""
    active_attempt = sql.scalar(
        select(ClaimSessionRow.id)
        .where(
            ClaimSessionRow.claim_id == claim_id,
            ClaimSessionRow.project_id == project_id,
            ClaimSessionRow.status.in_(
                [AttemptStatus.PENDING.value, AttemptStatus.IN_PROGRESS.value]
            ),
        )
        .limit(1)
    )
    if active_attempt is not None:
        raise ConflictError("claim_attempt_active", "Another claim conversation is active")

    resumable_runtime = sql.scalar(
        select(SessionRow.id)
        .join(ClaimSessionRow, ClaimSessionRow.runtime_session_id == SessionRow.id)
        .where(
            ClaimSessionRow.claim_id == claim_id,
            ClaimSessionRow.project_id == project_id,
            SessionRow.project_id == project_id,
            SessionRow.status.not_in(
                [
                    SessionStatus.COMPLETED.value,
                    SessionStatus.FAILED.value,
                    SessionStatus.TERMINATED.value,
                ]
            ),
        )
        .limit(1)
    )
    if resumable_runtime is not None:
        raise ConflictError("claim_attempt_active", "A prior runtime is still resumable")

    active_assignment = sql.scalar(
        select(WorkerAssignmentRow.session_id)
        .join(ClaimSessionRow, ClaimSessionRow.runtime_session_id == WorkerAssignmentRow.session_id)
        .where(
            ClaimSessionRow.claim_id == claim_id,
            ClaimSessionRow.project_id == project_id,
            WorkerAssignmentRow.lease_expires_at > func.clock_timestamp(),
        )
        .limit(1)
    )
    if active_assignment is not None:
        raise ConflictError("claim_voice_settling", "A worker still owns a claim runtime")

    active_turn = sql.scalar(
        select(TurnReceiptRow.id)
        .join(ClaimSessionRow, ClaimSessionRow.runtime_session_id == TurnReceiptRow.session_id)
        .where(
            ClaimSessionRow.claim_id == claim_id,
            ClaimSessionRow.project_id == project_id,
            TurnReceiptRow.project_id == project_id,
            TurnReceiptRow.status.in_(["accepted", "running"]),
        )
        .limit(1)
    )
    if active_turn is not None:
        raise ConflictError("claim_voice_settling", "A claim turn is still active")


class CustomerIntake:
    def __init__(self, claims: CustomerClaimService):
        self.claims, self.sql = claims, claims.sql
        self.customer = claims.repo.customer
        self.project, self.claim_id = self.customer.project_id, self.customer.claim_id
        self.sessions = SessionService(self.sql)

    def lock(self) -> None:
        self.claims.repo.authorize(write=True)
        self.claims.repo.claim(self.claim_id, lock=True)

    def current(self) -> CustomerOperationRow | None:
        return self.sql.scalar(
            select(CustomerOperationRow)
            .where(
                CustomerOperationRow.claim_id == self.claim_id,
                CustomerOperationRow.project_id == self.project,
                CustomerOperationRow.result["kind"].as_string() == "browser_intake",
            )
            .order_by(CustomerOperationRow.created_at.desc())
            .limit(1)
        )

    def runtime(
        self, *, recover: bool = False, request_id: UUID | None = None
    ) -> SessionRow | None:
        self.lock()
        receipt = self.current()
        if receipt is None:
            return None
        if receipt.customer_session_id != self.customer.id:
            runtime_id = UUID(receipt.result["runtime_session_id"])
            if not recover or customer_voice_valid(self.sql, runtime_id):
                raise ConflictError(
                    "intake_owned_elsewhere", "Ask your operator to recover this conversation"
                )
            old_runtime = self.sql.get(SessionRow, runtime_id, with_for_update=True)
            if old_runtime is None or old_runtime.project_id != self.project:
                raise denied()
            if old_runtime.status not in {"completed", "failed", "terminated"}:
                self.sessions.stop_session(
                    self.project, runtime_id, expected_room=old_runtime.livekit_room
                )
            # A newly authorized grant can recover only an expired/revoked owner.
            # Append an immutable ownership receipt; the old connection's room is fenced.
            self.sql.add(
                CustomerOperationRow(
                    claim_id=self.claim_id,
                    project_id=self.project,
                    customer_session_id=self.customer.id,
                    request_key="browser-recover:" + str(request_id),
                    input_hash=digest({"kind": "browser_intake", "request_id": str(request_id)}),
                    result=dict(receipt.result),
                    created_at=self.sql.scalar(select(func.clock_timestamp())),
                )
            )
            self.sql.flush()
            append_change(
                self.sql, self.claim_id, self.project, category="browser_intake_recovered"
            )
        runtime = self.sql.get(
            SessionRow, UUID(receipt.result["runtime_session_id"]), with_for_update=True
        )
        if runtime is None or runtime.project_id != self.project:
            raise denied()
        return runtime

    def prepare(self, request_id: UUID) -> SessionRow:
        self.lock()
        if submission(self.sql, self.claim_id):
            raise ConflictError("intake_submitted", "This intake has already been submitted")
        claim = self.claims.repo.claim(self.claim_id, lock=True)
        self.claims._editable(claim)
        existing = self.runtime(recover=True, request_id=request_id)
        if existing is not None and existing.status == SessionStatus.FAILED.value:
            if not recovered_attempt_failure(
                self.sql, self.claim_id, self.project, existing.id
            ):
                raise ConflictError(
                    "intake_ended", "The failed conversation requires operator review"
                )
            if existing.livekit_room or voice_settling(self.sql, self.claim_id):
                raise ConflictError(
                    "claim_voice_settling", "Wait for the previous voice worker to stop"
                )
            existing = None
        # A staff-selected new immutable version applies only at a safe pause.
        # Never rewrite a runtime's pinned version or migrate an active room.
        selected_id = AccessSettings().customer_voice_versions.get(str(self.project))
        if (
            existing is not None
            and existing.status == "paused"
            and selected_id
            and selected_id != existing.agent_version_id
        ):
            selected = self.sql.get(AgentVersionRow, selected_id)
            if not (
                selected
                and selected.project_id == self.project
                and selected.organization_id == existing.organization_id
                and selected.agent_id == existing.agent_id
                and selected.status == "published"
                and any(
                    t.get("tool_name") == "propose_claim_fields" and t.get("enabled", True)
                    for t in selected.tools
                )
            ):
                raise ConflictError(
                    "customer_voice_unavailable",
                    "The configured version cannot recover this conversation",
                )
            role = self.sql.scalar(
                select(MembershipRow.role).where(
                    MembershipRow.organization_id == selected.organization_id,
                    MembershipRow.user_id == claim.created_by,
                )
            )
            if role not in {"owner", "admin", "developer"}:
                raise ConflictError(
                    "customer_voice_unavailable", "Claims operator assistance is required"
                )
            if existing.livekit_room or voice_settling(self.sql, self.claim_id):
                raise ConflictError(
                    "claim_attempt_active", "Wait for the previous voice worker to stop"
                )
            self.end(None)
            existing = None
        if existing is not None:
            if existing.status in {"completed", "terminated", "failed"}:
                raise ConflictError(
                    "intake_ended", "The conversation ended; continue with the review form"
                )
            return existing
        return self._create(request_id, claim)

    def new_conversation(self, body: NewConversation) -> dict[str, str]:
        """Append a new intake; never reset terminal runtimes or submit claim data."""
        self.lock()
        key = "browser-new:" + str(body.request_id)
        fingerprint = digest(body.model_dump(mode="json"))
        prior = self.sql.scalar(
            select(CustomerOperationRow).where(
                CustomerOperationRow.customer_session_id == self.customer.id,
                CustomerOperationRow.request_key == key,
            )
        )
        if prior is not None:
            if prior.input_hash != fingerprint:
                raise ConflictError("idempotency_conflict", "Request ID was already used")
            return dict(prior.result)
        if submission(self.sql, self.claim_id):
            raise ConflictError("intake_submitted", "This intake has already been submitted")
        claim = self.claims.repo.claim(self.claim_id, lock=True)
        self.claims._editable(claim)
        existing = self.runtime(recover=True, request_id=body.request_id)
        if existing is None or existing.id != body.previous_session_id:
            raise ConflictError("stale_intake", "Reload the current conversation before continuing")
        if existing.status != "completed" and not (
            existing.status == SessionStatus.FAILED.value
            and recovered_attempt_failure(
                self.sql, self.claim_id, self.project, existing.id
            )
        ):
            raise ConflictError("intake_not_completed", "Complete the current conversation first")
        if existing.livekit_room or voice_settling(self.sql, self.claim_id):
            raise ConflictError(
                "claim_voice_settling", "Wait for the previous voice worker to stop"
            )
        runtime = self._create(uuid5(self.customer.id, "new:" + str(body.request_id)), claim)
        result = {
            "session_id": str(runtime.id),
            "previous_session_id": str(existing.id),
            "status": "created",
        }
        self.sql.add(
            CustomerOperationRow(
                claim_id=self.claim_id,
                project_id=self.project,
                customer_session_id=self.customer.id,
                request_key=key,
                input_hash=fingerprint,
                result=result,
            )
        )
        self.sql.flush()
        append_change(self.sql, self.claim_id, self.project, category="browser_intake_created")
        return result

    def _create(self, request_id: UUID, claim: ClaimRequestRow) -> SessionRow:
        self.claims._editable(claim)
        assert_claim_runtime_idle(self.sql, self.claim_id, self.project)
        version_id = AccessSettings().customer_voice_versions.get(str(self.project))
        version = self.sql.get(AgentVersionRow, version_id) if version_id else None
        if not (
            version
            and version.project_id == self.project
            and version.status == "published"
            and any(
                t.get("tool_name") == "propose_claim_fields" and t.get("enabled", True)
                for t in version.tools
            )
        ):
            raise AppError(
                code="customer_voice_unavailable",
                message="Your operator must configure a published claim voice agent",
                status_code=503,
            )
        role = self.sql.scalar(
            select(MembershipRow.role).where(
                MembershipRow.organization_id == version.organization_id,
                MembershipRow.user_id == claim.created_by,
            )
        )
        if role not in {"owner", "admin", "developer"}:
            raise AppError(
                code="customer_voice_unavailable",
                message="Claims operator assistance is required",
                status_code=503,
            )
        # Claims cannot be scheduled into a PSTN call by this browser operation.
        if claim.status in {"registered", "scheduled"}:
            self.claims.transition(
                self.claim_id,
                ClaimTransition(
                    expected_claim_revision=claim.revision,
                    target=ClaimStatus.IN_PROGRESS,
                ),
                "browser-start:" + str(self.customer.id),
            )
        runtime = self.sessions.create_session(
            self.project,
            SessionCreateRequest(
                agent_id=version.agent_id,
                agent_version_id=version.id,
                client_request_id=uuid5(self.customer.id, str(request_id)),
            ),
        )
        attempt = self.claims.create_attempt(
            self.claim_id,
            AttemptCreate(
                expected_claim_revision=claim.revision,
                runtime_session_id=runtime.id,
            ),
            "browser-bind:" + str(self.customer.id) + ":" + str(request_id),
        )
        assert attempt.claim_session is not None
        self.sql.add(
            CustomerOperationRow(
                claim_id=self.claim_id,
                project_id=self.project,
                customer_session_id=self.customer.id,
                request_key="browser-intake:" + str(request_id),
                input_hash=digest({"kind": "browser_intake", "request_id": str(request_id)}),
                result={
                    "kind": "browser_intake",
                    "runtime_session_id": str(runtime.id),
                    "claim_session_id": str(attempt.claim_session.claim_session_id),
                },
                created_at=self.sql.scalar(select(func.clock_timestamp())),
            )
        )
        self.sql.flush()
        result = self.sql.get(SessionRow, runtime.id)
        assert result is not None
        return result

    def end(self, expected_room: str | None) -> dict[str, str]:
        runtime = self.runtime()
        if runtime is None:
            return {"state": "review"}
        terminal = runtime.status in {"completed", "failed", "terminated"}
        if not terminal and runtime.livekit_room != expected_room:
            raise ConflictError(
                "stale_voice_connection", "A newer conversation connection is active"
            )
        if not terminal:
            self.sessions.complete_session(self.project, runtime.id)
        attempt = self.sql.scalar(
            select(ClaimSessionRow)
            .where(
                ClaimSessionRow.runtime_session_id == runtime.id,
                ClaimSessionRow.claim_id == self.claim_id,
            )
            .with_for_update()
        )
        if attempt and attempt.status in {"pending", "in_progress"}:
            attempt.status = (
                "failed"
                if runtime.status == "failed"
                else "cancelled"
                if runtime.status == "terminated"
                else "completed"
            )
            attempt.revision += 1
            attempt.ended_at = utcnow()
            claim = self.claims.repo.claim(self.claim_id, lock=True)
            claim.revision += 1
            claim.updated_at = utcnow()
            append_change(self.sql, self.claim_id, self.project, category="browser_intake_ended")
        # Ending voice never confirms accuracy or submits the intake.
        return {"state": "settling" if voice_settling(self.sql, self.claim_id) else "review"}

    def submit(self, body: SubmitIntake, key: str) -> dict[str, Any]:
        self.lock()
        review = ReviewService(self.claims)
        fingerprint, replay = review.replay(
            self.claim_id, key, "intake_submit", body.model_dump(mode="json")
        )
        if replay is not None:
            return replay
        previous = submission(self.sql, self.claim_id)
        if previous:
            if previous["snapshot_digest"] != body.snapshot_digest:
                raise ConflictError(
                    "intake_submitted", "A different intake snapshot was already submitted"
                )
            return review.receipt(self.claim_id, key, fingerprint, previous)
        if self.sql.scalar(
            select(ClaimSessionRow.id)
            .where(
                ClaimSessionRow.claim_id == self.claim_id,
                ClaimSessionRow.status.in_(["pending", "in_progress"]),
            )
            .limit(1)
        ):
            raise ConflictError("claim_attempt_active", "End the conversation before submitting")
        if voice_settling(self.sql, self.claim_id):
            raise ConflictError(
                "claim_voice_settling", "The voice worker is still stopping; wait before submitting"
            )
        # Existing confirmation validates completeness, revisions, digest, customer
        # principal, and explicit accuracy text. It is an atomic dependency, not submission.
        confirmed = review.confirm(self.claim_id, body, "submit-confirm:" + digest(key))
        result = {
            "kind": "intake_submission",
            "state": "submitted",
            "submission_id": confirmed["confirmation_id"],
            "snapshot_digest": body.snapshot_digest,
            "submitted_at": utcnow().isoformat(),
            "destination": "claims_review",
        }
        review.receipt(self.claim_id, key, fingerprint, result)
        append_change(self.sql, self.claim_id, self.project, category="intake_submitted")
        return result
