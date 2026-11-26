"""Authorized transactional intake operations. Callers own the unit of work/commit."""

import hashlib
import json
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from xymphony_api.claims.contracts import (
    AttemptCreate,
    AttemptRecoveryEvidence,
    AttemptStatus,
    AttemptTransition,
    AttemptView,
    ClaimChange,
    ClaimSnapshot,
    ClaimStatus,
    ClaimTransition,
    ClaimView,
    Confirmation,
    ExpectedClaim,
    FieldChange,
    FieldMutation,
    FieldState,
    FieldUpdate,
    FormSchema,
    FormView,
    MutationResult,
    OperationView,
    RecoverStaleAttempt,
    Registration,
    RuntimeProposalBatch,
    utcnow,
)
from xymphony_api.claims.fixtures import motor_schema
from xymphony_api.claims.form_engine import (
    condition_value,
    evaluate,
    field_spec,
    invalid,
    update_fields,
    validate_value,
    value_hash,
)
from xymphony_api.claims.lifecycle import attempt_transition_allowed, transition_allowed
from xymphony_api.claims.models import (
    ClaimFormRow,
    ClaimOperationRow,
    ClaimRequestRow,
    ClaimSchemaRow,
    ClaimSessionRow,
)
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.models import (
    ConversationMessageRow,
    SessionRow,
    TurnReceiptRow,
    WorkerAssignmentRow,
)
from xymphony_contracts.enums import SessionEndReason, SessionStatus


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


class ClaimService:
    def __init__(self, sql: Session, project_id: UUID, actor_id: UUID) -> None:
        self.sql = sql
        self.repo = ClaimRepository(sql, project_id, actor_id)

    def _definition(self, row: ClaimSchemaRow) -> FormSchema:
        if digest(row.definition) != row.definition_hash:
            raise ConflictError(
                "claim_schema_corrupt", "The pinned schema failed integrity validation"
            )
        return FormSchema.model_validate(row.definition)

    def _snapshot(self, claim: ClaimRequestRow) -> ClaimSnapshot:
        form = self.repo.form(claim.id)
        schema = self.repo.schema(claim.schema_id)
        definition = self._definition(schema)
        fields = {key: FieldState.model_validate(value) for key, value in form.fields.items()}
        from xymphony_api.claims.review import evidence_states

        requirements, progress = evaluate(definition, fields, evidence_states(self.sql, claim.id))
        organization_id, _ = self.repo.authorize()
        return ClaimSnapshot(
            claim=ClaimView(
                claim_id=claim.id,
                claim_reference=claim.reference,
                project_id=claim.project_id,
                organization_id=organization_id,
                requester_name=claim.requester_name,
                contact_phone=claim.contact_phone,
                claim_type=claim.claim_type,
                assistance_mode=cast(Literal["immediate", "scheduled"], claim.assistance_mode),
                scheduled_at=claim.scheduled_at,
                timezone=claim.timezone,
                status=ClaimStatus(claim.status),
                revision=claim.revision,
                schema_id=schema.id,
                schema_version=schema.version,
                created_at=claim.created_at,
                updated_at=claim.updated_at,
                started_at=claim.started_at,
                completed_at=claim.completed_at,
                cancelled_at=claim.cancelled_at,
            ),
            form=FormView(
                form_id=form.id,
                claim_id=claim.id,
                schema_id=schema.id,
                schema_version=schema.version,
                form_revision=form.revision,
                fields=fields,
                definition=definition,
                requirements=requirements,
                progress=progress,
                created_at=form.created_at,
                updated_at=form.updated_at,
            ),
        )

    def get(self, claim_id: UUID) -> ClaimSnapshot:
        self.repo.authorize()
        # Lock the aggregate root until the snapshot is assembled, so READ COMMITTED
        # cannot combine a new form with an old claim revision across separate SELECTs.
        return self._snapshot(self.repo.claim(claim_id, lock=True))

    def list_claims(
        self,
        limit: int,
        offset: int,
        *,
        q: str | None = None,
        status: ClaimStatus | None = None,
        claim_type: str | None = None,
    ) -> list[ClaimView]:
        self.repo.authorize()
        query = select(ClaimRequestRow).where(ClaimRequestRow.project_id == self.repo.project_id)
        if q and q.strip():
            # Escape LIKE metacharacters so user input is always a literal substring.
            literal = q.strip().replace("/", "//").replace("%", "/%").replace("_", "/_")
            pattern = f"%{literal}%"
            query = query.where(
                or_(
                    ClaimRequestRow.requester_name.ilike(pattern, escape="/"),
                    ClaimRequestRow.reference.ilike(pattern, escape="/"),
                )
            )
        if status is not None:
            query = query.where(ClaimRequestRow.status == status)
        if claim_type is not None:
            query = query.where(ClaimRequestRow.claim_type == claim_type)
        rows = self.sql.scalars(
            query.order_by(ClaimRequestRow.created_at.desc(), ClaimRequestRow.id)
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._snapshot(row).claim for row in rows]

    def _replay(
        self, key: str, action: str, body: BaseModel, target: str
    ) -> tuple[str, MutationResult | None]:
        if not 1 <= len(key) <= 128 or any(ord(char) < 33 or ord(char) > 126 for char in key):
            raise AppError(
                code="claim_invalid_idempotency_key", message="Invalid request key", status_code=422
            )
        fingerprint = digest(
            {
                "action": action,
                "target": target,
                "body": body.model_dump(mode="json"),
                "actor_id": str(self.repo.actor_id),
            }
        )
        previous = self.repo.operation(key)
        if previous:
            if previous.input_hash != fingerprint:
                raise ConflictError(
                    "claim_idempotency_conflict",
                    "Request key was already used for a different operation",
                )
            return fingerprint, MutationResult.model_validate(previous.result)
        return fingerprint, None

    def _receipt(
        self,
        claim: ClaimRequestRow,
        key: str,
        fingerprint: str,
        action: str,
        changed: tuple[str, ...] = (),
        attempt: ClaimSessionRow | None = None,
        turn_id: UUID | None = None,
        recovery: AttemptRecoveryEvidence | None = None,
    ) -> MutationResult:
        self.sql.flush()
        snapshot = self._snapshot(claim)
        operation_id = uuid4()
        change = ClaimChange(
            change_id=operation_id,
            claim_id=claim.id,
            claim_revision=claim.revision,
            claim_session_id=attempt.id if attempt else None,
            runtime_session_id=attempt.runtime_session_id if attempt else None,
            turn_id=turn_id,
            actor_kind="runtime"
            if turn_id
            else (
                "customer" if getattr(self.repo, "principal_kind", "") == "customer" else "operator"
            ),
            form_id=snapshot.form.form_id,
            schema_id=claim.schema_id,
            schema_version=snapshot.form.schema_version,
            form_revision=snapshot.form.form_revision,
            action=action,
            recovery=recovery,
            at=utcnow(),
            fields=tuple(
                FieldChange(
                    field_id=key,
                    field_revision=snapshot.form.fields[key].revision,
                    status=snapshot.form.fields[key].status,
                )
                for key in changed
            ),
        )
        result = MutationResult(
            snapshot=snapshot,
            operation=OperationView(operation_id=operation_id, action=action, change=change),
            claim_session=self._attempt_view(attempt) if attempt else None,
        )
        self.sql.add(
            ClaimOperationRow(
                id=operation_id,
                project_id=self.repo.project_id,
                claim_id=claim.id,
                request_key=key,
                input_hash=fingerprint,
                actor_id=self.repo.actor_id,
                action=action,
                result=result.model_dump(mode="json"),
            )
        )
        self.sql.flush()
        from xymphony_api.claims.events import append_change

        append_change(
            self.sql,
            claim.id,
            claim.project_id,
            changed,
            category=(
                "attempt_recovery"
                if recovery is not None
                else "fields"
                if changed
                else "claim"
            ),
        )
        return result

    def register(self, body: Registration, key: str) -> MutationResult:
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, "registered", body, "registration")
        if replay:
            return replay
        if body.scheduled_at is not None and body.scheduled_at <= utcnow():
            raise AppError(
                code="claim_schedule_in_past",
                message="Choose a future preferred time",
                status_code=422,
            )
        definition = motor_schema()
        schema = self.sql.scalar(
            select(ClaimSchemaRow).where(
                ClaimSchemaRow.project_id == self.repo.project_id,
                ClaimSchemaRow.schema_key == definition.schema_key,
                ClaimSchemaRow.version == definition.version,
            )
        )
        if schema is None:
            schema = ClaimSchemaRow(
                id=uuid4(),
                project_id=self.repo.project_id,
                schema_key=definition.schema_key,
                version=definition.version,
                definition=definition.model_dump(mode="json"),
                definition_hash=digest(definition.model_dump(mode="json")),
            )
            self.sql.add(schema)
            self.sql.flush()
        # A changed fixture must be released as a new version, never reinterpret old claims.
        if schema.definition_hash != digest(definition.model_dump(mode="json")):
            raise ConflictError(
                "claim_schema_conflict", "The schema version already has a definition"
            )
        now = utcnow()
        claim = ClaimRequestRow(
            id=uuid4(),
            project_id=self.repo.project_id,
            reference="CLM-" + uuid4().hex.upper(),
            schema_id=schema.id,
            requester_name=body.requester_name,
            contact_phone=body.contact_phone,
            claim_type=body.claim_type,
            assistance_mode=body.assistance_mode,
            scheduled_at=body.scheduled_at,
            timezone=body.timezone,
            status=ClaimStatus.REGISTERED.value,
            revision=1,
            created_by=self.repo.actor_id,
            created_at=now,
            updated_at=now,
        )
        self.sql.add(claim)
        self.sql.flush()
        states = {spec.id: FieldState() for spec in definition.fields}
        states["claimantName"] = FieldState(
            value=body.requester_name, status="awaiting_confirmation"
        )
        states["contactNumber"] = FieldState(
            value=body.contact_phone, status="awaiting_confirmation"
        )
        form = ClaimFormRow(
            id=uuid4(),
            project_id=self.repo.project_id,
            claim_id=claim.id,
            schema_id=schema.id,
            revision=1,
            created_at=now,
            updated_at=now,
            fields={k: v.model_dump(mode="json") for k, v in states.items()},
        )
        self.sql.add(form)
        return self._receipt(claim, key, fingerprint, "registered", tuple(states))

    def _conflict(self, claim: ClaimRequestRow) -> None:
        raise AppError(
            code="claim_revision_conflict",
            message="State changed; review before retrying",
            status_code=409,
            details={"snapshot": self._snapshot(claim).model_dump(mode="json")},
        )

    @staticmethod
    def _editable(claim: ClaimRequestRow) -> None:
        if claim.status in {"completed", "cancelled"}:
            raise ConflictError("claim_terminal", "This claim is read-only")

    def mutate_field(
        self, claim_id: UUID, field_id: str, body: FieldMutation, key: str, action: str
    ) -> MutationResult:
        _, role = self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, action, body, f"{claim_id}:{field_id}")
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        form = self.repo.form(claim.id, lock=True)
        definition = self._definition(self.repo.schema(claim.schema_id))
        spec = field_spec(definition, field_id)
        states = {k: FieldState.model_validate(v) for k, v in form.fields.items()}
        current = states[field_id]
        if (
            form.revision != body.expected_form_revision
            or current.revision != body.expected_field_revision
        ):
            self._conflict(claim)
        if action == "confirmed":
            if (
                self.repo.actor_id is None
                or role not in {"owner", "admin"}
                or "operator_review" not in spec.confirmation_sources
            ):
                raise AppError(
                    code="claim_confirmation_forbidden",
                    message="Explicit operator review is not permitted for this actor/field",
                    status_code=403,
                )
            if (
                current.value is None
                or current.status != "awaiting_confirmation"
                or condition_value(spec.applicable_when, states) is not True
            ):
                raise ConflictError("claim_confirmation_invalid", "This field cannot be confirmed")
            validate_value(spec, current.value)
            updated = dict(states)
            revision = current.revision + 1
            updated[field_id] = FieldState(
                value=current.value,
                status="confirmed",
                revision=revision,
                confirmation=Confirmation(
                    source="operator_review",
                    actor_id=self.repo.actor_id,
                    at=utcnow(),
                    value_revision=current.revision,
                    confirmed_revision=revision,
                    value_hash=value_hash(current.value),
                ),
            )
        elif action == "marked_not_applicable":
            updated = update_fields(definition, states, field_id, None, not_applicable=True)
        elif isinstance(body, FieldUpdate) and action == body.action:
            updated = update_fields(definition, states, field_id, body.value)
        else:
            raise invalid("claim_invalid_action")
        changed = tuple(k for k in states if states[k] != updated[k])
        form.fields = {k: v.model_dump(mode="json") for k, v in updated.items()}
        form.revision += 1
        form.updated_at = utcnow()
        claim.revision += 1
        claim.updated_at = form.updated_at
        # Any edit/review invalidates a previously staged final review.
        if claim.status == "ready_for_review":
            claim.status = "in_progress"
        return self._receipt(claim, key, fingerprint, action, changed)

    def propose_batch(self, claim_id: UUID, body: RuntimeProposalBatch, key: str) -> MutationResult:
        """Internal runtime operation; caller supplies scoped runtime authorization."""
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, "runtime_proposed", body, str(claim_id))
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        attempt = self.repo.attempt(claim_id, body.claim_session_id)
        if attempt.runtime_session_id != body.runtime_session_id or attempt.status not in {
            "pending",
            "in_progress",
        }:
            raise ConflictError("claim_runtime_unavailable", "Claim attempt is unavailable")
        form = self.repo.form(claim_id, lock=True)
        if form.revision != body.expected_form_revision:
            self._conflict(claim)
        definition = self._definition(self.repo.schema(claim.schema_id))
        states = {k: FieldState.model_validate(v) for k, v in form.fields.items()}
        proposed = {item.field_id: item.value for item in body.proposals}
        for key_id, value in proposed.items():
            spec = field_spec(definition, key_id)
            if not spec.customer_editable:
                raise invalid("claim_runtime_field_forbidden")
            validate_value(spec, value)

        def depth(key_id: str) -> int:
            condition = field_spec(definition, key_id).applicable_when
            return 0 if condition is None else 1 + depth(condition.field_id)

        updated = dict(states)
        # A current human correction/review is authoritative across later turns,
        # not only against concurrent writes. Use existing immutable provenance;
        # do not add model-writable authority flags to the proposal contract.
        protected = set()
        audit = self.sql.execute(
            select(ClaimOperationRow.result["operation"]["change"]).where(
                ClaimOperationRow.claim_id == claim_id,
                ClaimOperationRow.project_id == self.repo.project_id,
                ClaimOperationRow.action.in_(
                    ["corrected", "proposed", "confirmed", "marked_not_applicable"]
                ),
            )
        )
        for (change,) in audit:
            if change.get("actor_kind") not in {"operator", "customer"}:
                continue
            for field in change.get("fields", []):
                field_id = field["field_id"]
                current = states.get(field_id)
                if (
                    current
                    and current.revision == field["field_revision"]
                    and (current.value is not None or current.status == "not_applicable")
                ):
                    protected.add(field_id)
        # Parents first: a controlling answer may invalidate dependent evidence.
        for key_id in sorted(proposed, key=lambda key_id: (depth(key_id), key_id)):
            if key_id in protected:
                continue
            if updated[key_id].value != proposed[key_id]:
                candidate = update_fields(definition, updated, key_id, proposed[key_id])
                if any(candidate[field_id] != states[field_id] for field_id in protected):
                    continue
                updated = candidate
        changed = tuple(k for k in states if states[k] != updated[k])
        if changed:
            form.fields = {k: v.model_dump(mode="json") for k, v in updated.items()}
            form.revision += 1
            form.updated_at = utcnow()
            claim.revision += 1
            claim.updated_at = form.updated_at
            if claim.status == "ready_for_review":
                claim.status = "in_progress"
        return self._receipt(
            claim,
            key,
            fingerprint,
            "runtime_proposed",
            changed,
            attempt=attempt,
            turn_id=body.turn_id,
        )

    def transition(self, claim_id: UUID, body: ClaimTransition, key: str) -> MutationResult:
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, "claim_transition", body, str(claim_id))
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        if claim.revision != body.expected_claim_revision:
            self._conflict(claim)
        transition_allowed(ClaimStatus(claim.status), body.target)
        if body.target == ClaimStatus.SCHEDULED and claim.assistance_mode != "scheduled":
            raise ConflictError(
                "claim_schedule_missing", "No preferred scheduled time was registered"
            )
        if body.target in {ClaimStatus.READY_FOR_REVIEW, ClaimStatus.COMPLETED}:
            if not self._snapshot(claim).form.progress.ready_for_review:
                raise ConflictError("claim_not_ready", "Required intake information is incomplete")
        if body.target in {ClaimStatus.COMPLETED, ClaimStatus.CANCELLED}:
            active = self.sql.scalar(
                select(ClaimSessionRow.id)
                .where(
                    ClaimSessionRow.claim_id == claim.id,
                    ClaimSessionRow.status.in_(["pending", "in_progress"]),
                )
                .limit(1)
            )
            if active:
                raise ConflictError(
                    "claim_attempt_active", "Finish or cancel active attempts first"
                )
        claim.status = body.target.value
        claim.revision += 1
        claim.updated_at = utcnow()
        if body.target == ClaimStatus.IN_PROGRESS and claim.started_at is None:
            claim.started_at = claim.updated_at
        if body.target == ClaimStatus.COMPLETED:
            claim.completed_at = claim.updated_at
        if body.target == ClaimStatus.CANCELLED:
            claim.cancelled_at = claim.updated_at
        return self._receipt(claim, key, fingerprint, "claim_transition")

    def reopen(self, claim_id: UUID, body: ExpectedClaim, key: str) -> MutationResult:
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, "reopened", body, str(claim_id))
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        if claim.revision != body.expected_claim_revision:
            self._conflict(claim)
        claim.status = "in_progress"
        claim.started_at = claim.started_at or utcnow()
        claim.updated_at = utcnow()
        claim.revision += 1
        return self._receipt(claim, key, fingerprint, "reopened")

    @staticmethod
    def _attempt_view(row: ClaimSessionRow) -> AttemptView:
        return AttemptView(
            claim_session_id=row.id,
            claim_id=row.claim_id,
            runtime_session_id=row.runtime_session_id,
            attempt_number=row.attempt_number,
            status=AttemptStatus(row.status),
            revision=row.revision,
            created_at=row.created_at,
            started_at=row.started_at,
            ended_at=row.ended_at,
        )

    def attempts(self, claim_id: UUID, limit: int, offset: int) -> list[AttemptView]:
        self.repo.authorize()
        self.repo.claim(claim_id)
        rows = self.sql.scalars(
            select(ClaimSessionRow)
            .where(
                ClaimSessionRow.claim_id == claim_id,
                ClaimSessionRow.project_id == self.repo.project_id,
            )
            .order_by(ClaimSessionRow.attempt_number)
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._attempt_view(row) for row in rows]

    def get_attempt(self, claim_id: UUID, attempt_id: UUID) -> AttemptView:
        self.repo.authorize()
        self.repo.claim(claim_id)
        return self._attempt_view(self.repo.attempt(claim_id, attempt_id))

    def create_attempt(self, claim_id: UUID, body: AttemptCreate, key: str) -> MutationResult:
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(key, "attempt_created", body, str(claim_id))
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        if claim.revision != body.expected_claim_revision:
            self._conflict(claim)
        if body.runtime_session_id:
            runtime = self.sql.scalar(
                select(SessionRow)
                .where(
                    SessionRow.id == body.runtime_session_id,
                    SessionRow.project_id == self.repo.project_id,
                )
                .with_for_update()
            )
            if runtime is None:
                raise NotFoundError("Runtime session not found")
            if runtime.status in {"completed", "failed", "terminated"}:
                raise ConflictError("claim_runtime_ended", "Runtime session has ended")
            if self.sql.scalar(
                select(ClaimSessionRow.id).where(ClaimSessionRow.runtime_session_id == runtime.id)
            ):
                raise ConflictError("claim_runtime_bound", "Runtime session is already associated")
        number = (
            self.sql.scalar(
                select(func.max(ClaimSessionRow.attempt_number)).where(
                    ClaimSessionRow.claim_id == claim.id
                )
            )
            or 0
        )
        attempt = ClaimSessionRow(
            id=uuid4(),
            project_id=self.repo.project_id,
            claim_id=claim.id,
            runtime_session_id=body.runtime_session_id,
            attempt_number=number + 1,
            revision=1,
            status="pending",
        )
        self.sql.add(attempt)
        claim.revision += 1
        claim.updated_at = utcnow()
        return self._receipt(claim, key, fingerprint, "attempt_created", attempt=attempt)

    def transition_attempt(
        self, claim_id: UUID, attempt_id: UUID, body: AttemptTransition, key: str
    ) -> MutationResult:
        self.repo.authorize(write=True)
        fingerprint, replay = self._replay(
            key, "attempt_transition", body, f"{claim_id}:{attempt_id}"
        )
        if replay:
            return replay
        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        attempt = self.repo.attempt(claim_id, attempt_id)
        if (
            claim.revision != body.expected_claim_revision
            or attempt.revision != body.expected_attempt_revision
        ):
            self._conflict(claim)
        attempt_transition_allowed(AttemptStatus(attempt.status), body.target)
        attempt.status = body.target.value
        attempt.revision += 1
        now = utcnow()
        if body.target == AttemptStatus.IN_PROGRESS:
            attempt.started_at = now
        else:
            attempt.ended_at = now
        claim.revision += 1
        claim.updated_at = now
        return self._receipt(claim, key, fingerprint, "attempt_transition", attempt=attempt)

    def recover_stale_failed_attempt(
        self,
        claim_id: UUID,
        attempt_id: UUID,
        body: RecoverStaleAttempt,
        key: str,
    ) -> MutationResult:
        """Atomically fail a narrowly evidenced stale runtime and its claim attempt.

        The voice worker's session advisory lock and assignment row are fenced before
        acquiring organization/claim locks. Failure details are derived only from the
        durable uncertain turn receipt; callers cannot provide or replace them.
        """
        self.repo.authorize()
        action = "attempt_failure_recovered"
        target = f"{claim_id}:{attempt_id}"
        fingerprint, replay = self._replay(key, action, body, target)
        if replay is not None:
            return replay

        # Read without a row lock first: runtime writers lock assignment ownership
        # before they lock the claim aggregate.
        runtime_id = self.sql.scalar(
            select(ClaimSessionRow.runtime_session_id).where(
                ClaimSessionRow.id == attempt_id,
                ClaimSessionRow.claim_id == claim_id,
                ClaimSessionRow.project_id == self.repo.project_id,
            )
        )
        if runtime_id is None or runtime_id != body.expected_runtime_session_id:
            raise ConflictError("claim_recovery_scope_mismatch", "Attempt runtime does not match")

        self.sql.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": str(runtime_id)},
        )
        assignment = self.sql.get(
            WorkerAssignmentRow, runtime_id, with_for_update=True, populate_existing=True
        )
        now = cast(
            datetime, self.sql.execute(select(func.clock_timestamp())).scalar_one()
        )
        if assignment is not None and assignment.lease_expires_at > now:
            raise ConflictError(
                "claim_recovery_worker_active", "A valid worker lease still owns this runtime"
            )

        organization_id, _ = self.repo.authorize(write=True)
        # Identical concurrent requests can reach the fence together. Recheck the
        # operation ledger after serialization so the second request replays safely.
        fingerprint, replay = self._replay(key, action, body, target)
        if replay is not None:
            return replay

        claim = self.repo.claim(claim_id, lock=True)
        self._editable(claim)
        if claim.status != ClaimStatus.IN_PROGRESS:
            raise ConflictError("claim_recovery_state_conflict", "Claim is not in progress")
        if claim.revision != body.expected_claim_revision:
            self._conflict(claim)

        attempt = self.repo.attempt(claim_id, attempt_id)
        if (
            attempt.revision != body.expected_attempt_revision
            or attempt.runtime_session_id != runtime_id
            or attempt.status != AttemptStatus.PENDING.value
            or attempt.started_at is not None
            or attempt.ended_at is not None
        ):
            raise ConflictError("claim_recovery_state_conflict", "Attempt is no longer recoverable")

        active_attempts = self.sql.scalars(
            select(ClaimSessionRow.id).where(
                ClaimSessionRow.claim_id == claim_id,
                ClaimSessionRow.project_id == self.repo.project_id,
                ClaimSessionRow.status.in_(
                    [AttemptStatus.PENDING.value, AttemptStatus.IN_PROGRESS.value]
                ),
            )
        ).all()
        if list(active_attempts) != [attempt_id]:
            raise ConflictError(
                "claim_recovery_state_conflict", "Other active claim attempts exist"
            )

        runtime = self.sql.scalar(
            select(SessionRow)
            .where(
                SessionRow.id == runtime_id,
                SessionRow.project_id == self.repo.project_id,
                SessionRow.organization_id == organization_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            runtime is None
            or runtime.status != SessionStatus.PAUSED.value
            or runtime.ended_at is not None
            or runtime.livekit_room is not None
            or runtime.end_reason is not None
            or runtime.error_code not in {None, "context_budget_exceeded"}
        ):
            raise ConflictError(
                "claim_recovery_state_conflict", "Runtime is not a stale failed turn"
            )

        receipts = self.sql.scalars(
            select(TurnReceiptRow)
            .where(
                TurnReceiptRow.session_id == runtime_id,
                TurnReceiptRow.project_id == self.repo.project_id,
            )
            .with_for_update()
        ).all()
        if (
            len(receipts) != 1
            or receipts[0].status != "uncertain"
            or receipts[0].error_category != "context_budget_exceeded"
            or receipts[0].response is not None
            or receipts[0].lease_expires_at > now
        ):
            raise ConflictError(
                "claim_recovery_evidence_missing", "Persisted failure evidence is insufficient"
            )
        receipt = receipts[0]
        assistant_message = self.sql.scalar(
            select(ConversationMessageRow.id)
            .where(
                ConversationMessageRow.session_id == runtime_id,
                ConversationMessageRow.organization_id == organization_id,
                ConversationMessageRow.role == "assistant",
            )
            .limit(1)
        )
        if assistant_message is not None:
            raise ConflictError(
                "claim_recovery_outcome_conflict",
                "An assistant outcome already exists for this runtime",
            )

        form = self.repo.form(claim_id, lock=True)
        generation_before = assignment.generation if assignment is not None else None
        lease_expired = assignment is not None and assignment.lease_expires_at <= now
        if assignment is not None:
            assignment.generation += 1
            assignment.lease_expires_at = now

        attempt.status = AttemptStatus.FAILED.value
        attempt.revision += 1
        attempt.ended_at = now
        runtime.status = SessionStatus.FAILED.value
        runtime.ended_at = now
        runtime.end_reason = SessionEndReason.ERROR.value
        runtime.error_code = receipt.error_category
        runtime.livekit_room = None
        runtime.updated_at = now
        claim.revision += 1
        claim.updated_at = now

        evidence = AttemptRecoveryEvidence(
            failure_code="context_budget_exceeded",
            previous_attempt_status="pending",
            resulting_attempt_status="failed",
            previous_runtime_status="paused",
            resulting_runtime_status="failed",
            turn_receipt_id=receipt.id,
            turn_outcome="uncertain",
            turn_error_category="context_budget_exceeded",
            worker_assignment_present=assignment is not None,
            worker_lease_expired=lease_expired,
            worker_lease_revoked=assignment is not None,
            worker_assignment_generation_before=generation_before,
            worker_assignment_generation_after=(
                assignment.generation if assignment is not None else None
            ),
            form_revision=form.revision,
        )
        return self._receipt(
            claim,
            key,
            fingerprint,
            action,
            attempt=attempt,
            recovery=evidence,
        )

    def operation(self, claim_id: UUID, operation_id: UUID) -> MutationResult:
        self.repo.authorize()
        self.repo.claim(claim_id)
        row = self.sql.scalar(
            select(ClaimOperationRow).where(
                ClaimOperationRow.id == operation_id,
                ClaimOperationRow.claim_id == claim_id,
                ClaimOperationRow.project_id == self.repo.project_id,
            )
        )
        if row is None:
            raise NotFoundError("Claim operation not found")
        return MutationResult.model_validate(row.result)

    def operations(self, claim_id: UUID, limit: int, offset: int) -> list[OperationView]:
        self.repo.authorize()
        self.repo.claim(claim_id)
        rows = self.sql.scalars(
            select(ClaimOperationRow)
            .where(
                ClaimOperationRow.claim_id == claim_id,
                ClaimOperationRow.project_id == self.repo.project_id,
            )
            .order_by(ClaimOperationRow.created_at, ClaimOperationRow.id)
            .offset(offset)
            .limit(limit)
        ).all()
        return [MutationResult.model_validate(row.result).operation for row in rows]

    def schema(self, schema_id: UUID) -> FormSchema:
        self.repo.authorize()
        return self._definition(self.repo.schema(schema_id))
