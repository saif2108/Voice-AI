"""Versioned intake contracts. No customer identity or transport authority is implied."""

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ClaimStatus(StrEnum):
    REGISTERED = "registered"
    SCHEDULED = "scheduled"
    IN_PROGRESS = "in_progress"
    AWAITING_CONFIRMATION = "awaiting_customer_confirmation"
    AWAITING_DOCUMENTS = "awaiting_documents"
    READY_FOR_REVIEW = "ready_for_review"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class AttemptStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    DISCONNECTED = "disconnected"
    CANCELLED = "cancelled"


FieldStatus = Literal[
    "pending", "awaiting_confirmation", "confirmed", "needs_correction", "not_applicable"
]
FieldValue = Annotated[StrictStr, Field(max_length=4000)] | StrictInt | StrictBool | None
FieldId = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")]


class Condition(Contract):
    """One bounded equality condition; no executable expressions or generated schemas."""

    field_id: FieldId
    equals: StrictStr | StrictBool | StrictInt


class FieldSpec(Contract):
    id: FieldId
    label: str = Field(min_length=1, max_length=120)
    type: Literal["string", "date", "money", "enum", "boolean", "integer"]
    format: Literal["phone_e164"] | None = None
    required: bool = True
    customer_editable: bool = True
    confirmation_required: bool = True
    confirmation_sources: tuple[Literal["operator_review"], ...] = ()
    allow_not_applicable: bool = False
    applicable_when: Condition | None = None
    allowed_values: tuple[str, ...] = Field(default=(), max_length=30)
    min_length: int = Field(default=1, ge=1, le=4000)
    max_length: int = Field(default=4000, ge=1, le=4000)
    minimum: int | None = None
    maximum: int | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    decimal_places: int = Field(default=2, ge=0, le=4)
    max_whole_digits: int = Field(default=12, ge=1, le=15)
    latest_date: date | None = None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.min_length > self.max_length:
            raise ValueError("Invalid length bounds")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Invalid numeric bounds")
        if (self.type == "money") != (self.currency is not None):
            raise ValueError("Currency is required only for money fields")
        if self.type == "enum" and not self.allowed_values:
            raise ValueError("Enum values are required")
        if self.format and self.type != "string":
            raise ValueError("Phone format requires a string field")
        if len(set(self.allowed_values)) != len(self.allowed_values):
            raise ValueError("Duplicate enum values")
        if self.allow_not_applicable and self.applicable_when is None:
            raise ValueError("Not applicable requires an applicability condition")
        return self


class RequirementSpec(Contract):
    id: FieldId
    label: str = Field(min_length=1, max_length=120)
    fields: tuple[FieldId, ...] = Field(default=(), max_length=30)
    document_id: FieldId | None = None
    # Preserve existing schema hashes when this new optional policy is absent.
    document_review_required: bool = Field(default=True, exclude_if=lambda value: value is True)
    required: bool = True
    applicable_when: Condition | None = None

    @model_validator(mode="after")
    def one_kind(self) -> Self:
        if bool(self.fields) == bool(self.document_id):
            raise ValueError("Requirement must name fields or one document")
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("Duplicate requirement fields")
        return self


class FormSchema(Contract):
    schema_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    version: int = Field(ge=1)
    claim_type: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    fields: tuple[FieldSpec, ...] = Field(min_length=1, max_length=30)
    requirements: tuple[RequirementSpec, ...] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def references(self) -> Self:
        by_id = {field.id: field for field in self.fields}
        if len(by_id) != len(self.fields):
            raise ValueError("Duplicate field IDs")
        if len({group.id for group in self.requirements}) != len(self.requirements):
            raise ValueError("Duplicate requirement IDs")
        for field in self.fields:
            visited = {field.id}
            current = field
            while current.applicable_when:
                target = current.applicable_when.field_id
                if target not in by_id or target in visited:
                    raise ValueError("Unknown or cyclic field dependency")
                visited.add(target)
                current = by_id[target]
        covered = {key for group in self.requirements for key in group.fields}
        if covered - by_id.keys() or any(f.required and f.id not in covered for f in self.fields):
            raise ValueError("Requirements must cover required fields and reference known fields")
        for group in self.requirements:
            if group.applicable_when and group.applicable_when.field_id not in by_id:
                raise ValueError("Unknown requirement dependency")
        conditions = [field.applicable_when for field in self.fields] + [
            group.applicable_when for group in self.requirements
        ]
        for condition in conditions:
            if condition is None:
                continue
            condition_spec = by_id[condition.field_id]
            expected = (
                bool
                if condition_spec.type == "boolean"
                else int
                if condition_spec.type == "integer"
                else str
            )
            if type(condition.equals) is not expected:
                raise ValueError("Condition value has the wrong field type")
            if (
                condition_spec.type == "enum"
                and condition.equals not in condition_spec.allowed_values
            ):
                raise ValueError("Condition references an unknown enum value")
        return self


class Confirmation(Contract):
    source: Literal["operator_review"]
    actor_id: UUID
    at: AwareDatetime
    value_revision: int = Field(ge=0)
    confirmed_revision: int = Field(ge=1)
    value_hash: str


class FieldState(Contract):
    value: FieldValue = None
    status: FieldStatus = "pending"
    revision: int = Field(default=1, ge=1)
    confirmation: Confirmation | None = None


class RequirementView(Contract):
    id: str
    label: str
    kind: Literal["fields", "document"]
    status: Literal["completed", "pending", "awaiting_confirmation", "not_applicable"]
    required: bool
    field_ids: tuple[str, ...]
    document_id: str | None


class Progress(Contract):
    completed: int
    total: int
    percent: int
    fields_ready: bool
    ready_for_review: bool
    blockers: tuple[str, ...]


class Registration(Contract):
    requester_name: str = Field(min_length=1, max_length=200)
    contact_phone: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")
    claim_type: Literal["motor_vehicle"] = "motor_vehicle"
    assistance_mode: Literal["immediate", "scheduled"]
    scheduled_at: AwareDatetime | None = None
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("requester_name")
    @classmethod
    def nonblank_name(cls, value: str) -> str:
        value = value.strip()
        if not value or any(ord(c) < 32 for c in value):
            raise ValueError("Name must contain text")
        return value

    @model_validator(mode="after")
    def scheduling(self) -> Self:
        if self.assistance_mode == "immediate":
            if self.scheduled_at is not None or self.timezone is not None:
                raise ValueError("Immediate requests cannot contain scheduling fields")
        else:
            if self.scheduled_at is None or self.timezone is None:
                raise ValueError("Scheduled requests require a timestamp and timezone")
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise ValueError("Unknown IANA timezone") from exc
        return self


class ExpectedClaim(Contract):
    expected_claim_revision: int = Field(strict=True, ge=1)


class ClaimTransition(ExpectedClaim):
    target: ClaimStatus


class AttemptCreate(ExpectedClaim):
    runtime_session_id: UUID | None = None


class AttemptTransition(ExpectedClaim):
    expected_attempt_revision: int = Field(strict=True, ge=1)
    target: AttemptStatus


class RecoverStaleAttempt(ExpectedClaim):
    """Optimistic guard for recovery; the failure reason is server-derived."""

    expected_attempt_revision: int = Field(strict=True, ge=1)
    expected_runtime_session_id: UUID


class FieldMutation(Contract):
    expected_form_revision: int = Field(strict=True, ge=1)
    expected_field_revision: int = Field(strict=True, ge=1)


class FieldUpdate(FieldMutation):
    action: Literal["proposed", "corrected"]
    value: FieldValue


class FieldProposal(Contract):
    field_id: FieldId
    value: FieldValue


class ProposalBatch(Contract):
    proposals: tuple[FieldProposal, ...] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def unique_fields(self) -> Self:
        if len({item.field_id for item in self.proposals}) != len(self.proposals):
            raise ValueError("Duplicate field proposals")
        return self


class RuntimeProposalBatch(ProposalBatch):
    # Supplied by the server adapter, never exposed as model tool arguments.
    expected_form_revision: int = Field(strict=True, ge=1)
    runtime_session_id: UUID
    claim_session_id: UUID
    turn_id: UUID


class ClaimView(Contract):
    claim_id: UUID
    claim_reference: str
    project_id: UUID
    organization_id: UUID
    requester_name: str
    contact_phone: str
    claim_type: str
    assistance_mode: Literal["immediate", "scheduled"]
    scheduled_at: AwareDatetime | None
    timezone: str | None
    status: ClaimStatus
    revision: int
    schema_id: UUID
    schema_version: int
    created_at: AwareDatetime
    updated_at: AwareDatetime
    started_at: AwareDatetime | None
    completed_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None


class AttemptView(Contract):
    claim_session_id: UUID
    claim_id: UUID
    runtime_session_id: UUID | None
    attempt_number: int
    status: AttemptStatus
    revision: int
    created_at: AwareDatetime
    started_at: AwareDatetime | None
    ended_at: AwareDatetime | None


class FormView(Contract):
    form_id: UUID
    claim_id: UUID
    schema_id: UUID
    schema_version: int
    form_revision: int
    fields: dict[str, FieldState]
    definition: FormSchema
    requirements: tuple[RequirementView, ...]
    progress: Progress
    created_at: AwareDatetime
    updated_at: AwareDatetime


class ClaimSnapshot(Contract):
    claim: ClaimView
    form: FormView


class FieldChange(Contract):
    field_id: str
    field_revision: int
    status: FieldStatus


class AttemptRecoveryEvidence(Contract):
    """Sanitized immutable evidence for a failed runtime/attempt recovery."""

    failure_code: Literal["context_budget_exceeded"]
    previous_attempt_status: Literal["pending"]
    resulting_attempt_status: Literal["failed"]
    previous_runtime_status: Literal["paused"]
    resulting_runtime_status: Literal["failed"]
    turn_receipt_id: UUID
    turn_outcome: Literal["uncertain"]
    turn_error_category: Literal["context_budget_exceeded"]
    worker_assignment_present: bool
    worker_lease_expired: bool
    worker_lease_revoked: bool
    worker_assignment_generation_before: int | None
    worker_assignment_generation_after: int | None
    form_revision: int
    form_revision_unchanged: Literal[True] = True


class ClaimChange(Contract):
    """Private committed-state metadata. Not published; contains no field/contact values."""

    type: Literal["ClaimChanged"] = "ClaimChanged"
    event_contract_version: Literal[1] = 1
    change_id: UUID
    claim_id: UUID
    claim_revision: int
    claim_session_id: UUID | None = None
    runtime_session_id: UUID | None = None
    turn_id: UUID | None = None
    actor_kind: Literal["operator", "runtime", "customer"] = "operator"
    form_id: UUID
    schema_id: UUID
    schema_version: int
    form_revision: int
    action: str
    fields: tuple[FieldChange, ...] = ()
    recovery: AttemptRecoveryEvidence | None = None
    at: AwareDatetime


class OperationView(Contract):
    operation_id: UUID
    action: str
    change: ClaimChange


class MutationResult(Contract):
    snapshot: ClaimSnapshot
    operation: OperationView
    claim_session: AttemptView | None = None


def utcnow() -> datetime:
    return datetime.now(UTC)
