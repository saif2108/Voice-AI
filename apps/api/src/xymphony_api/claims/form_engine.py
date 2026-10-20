"""Pure, bounded form rules. A model/browser may propose data, never readiness."""

import hashlib
import json
import re
from datetime import date
from typing import Literal, cast

from xymphony_api.claims.contracts import (
    Condition,
    FieldSpec,
    FieldState,
    FieldValue,
    FormSchema,
    Progress,
    RequirementView,
)
from xymphony_api.errors import AppError

LiteralRequirementStatus = Literal[
    "completed", "pending", "awaiting_confirmation", "not_applicable"
]


def invalid(code: str = "claim_invalid_value") -> AppError:
    return AppError(
        code=code, message="The field value does not satisfy the pinned schema", status_code=422
    )


def value_hash(value: FieldValue) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def validate_value(spec: FieldSpec, value: FieldValue) -> None:
    """None explicitly clears; empty strings and coercion are rejected. Money stays text."""
    if value is None:
        return
    if spec.type == "boolean":
        if type(value) is not bool:
            raise invalid()
        return
    if spec.type == "integer":
        if type(value) is not int:
            raise invalid()
        if (spec.minimum is not None and value < spec.minimum) or (
            spec.maximum is not None and value > spec.maximum
        ):
            raise invalid()
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or any(ord(c) < 32 and c not in "\n\r\t" for c in value)
    ):
        raise invalid()
    if not spec.min_length <= len(value) <= spec.max_length:
        raise invalid()
    if spec.type == "enum" and value not in spec.allowed_values:
        raise invalid()
    if spec.type == "date":
        try:
            parsed = date.fromisoformat(value)
        except ValueError as exc:
            raise invalid() from exc
        if parsed.isoformat() != value or (spec.latest_date and parsed > spec.latest_date):
            raise invalid()
    if spec.type == "money":
        fraction = rf"(?:\.\d{{1,{spec.decimal_places}}})?" if spec.decimal_places else ""
        if not re.fullmatch(rf"(?:0|[1-9]\d{{0,{spec.max_whole_digits - 1}}}){fraction}", value):
            raise invalid()
    if spec.format == "phone_e164" and not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise invalid()


def condition_value(condition: Condition | None, fields: dict[str, FieldState]) -> bool | None:
    if condition is None:
        return True
    state = fields[condition.field_id]
    if state.value is None or state.status in {"pending", "needs_correction", "not_applicable"}:
        return None
    # Python bool/int equality must not make a conditional true accidentally.
    return type(state.value) is type(condition.equals) and state.value == condition.equals


def field_spec(schema: FormSchema, field_id: str) -> FieldSpec:
    for spec in schema.fields:
        if spec.id == field_id:
            return spec
    raise invalid("claim_unknown_field")


def is_complete(spec: FieldSpec, state: FieldState, fields: dict[str, FieldState]) -> bool:
    if not spec.required and state.value is None and state.status == "pending":
        return True
    applicable = condition_value(spec.applicable_when, fields)
    if applicable is False:
        return spec.allow_not_applicable and state.status == "not_applicable"
    if (
        applicable is None
        or state.value is None
        or state.status in {"pending", "needs_correction", "not_applicable"}
    ):
        return False
    try:
        validate_value(spec, state.value)
    except AppError:
        return False
    if not spec.confirmation_required:
        return True
    proof = state.confirmation
    return bool(
        state.status == "confirmed"
        and proof
        and proof.source in spec.confirmation_sources
        and proof.confirmed_revision == state.revision
        and proof.value_hash == value_hash(state.value)
    )


def evaluate(
    schema: FormSchema, fields: dict[str, FieldState], evidence: dict[str, str] | None = None
) -> tuple[tuple[RequirementView, ...], Progress]:
    groups: list[RequirementView] = []
    for group in schema.requirements:
        applicable = condition_value(group.applicable_when, fields)
        status = "pending"
        if applicable is False:
            status = "not_applicable"
        elif applicable is True and group.fields:
            states = [fields[key] for key in group.fields]
            if all(
                is_complete(field_spec(schema, key), fields[key], fields) for key in group.fields
            ):
                status = "completed"
            elif all(
                state.value is not None
                and state.status not in {"pending", "needs_correction", "not_applicable"}
                for state in states
            ):
                status = "awaiting_confirmation"
        elif applicable is True and group.document_id:
            status = (evidence or {}).get(group.id, "pending")
        groups.append(
            RequirementView(
                id=group.id,
                label=group.label,
                kind="document" if group.document_id else "fields",
                status=cast("LiteralRequirementStatus", status),
                required=group.required,
                field_ids=group.fields,
                document_id=group.document_id,
            )
        )
    required = [group for group in groups if group.required and group.status != "not_applicable"]
    completed = sum(group.status == "completed" for group in required)
    # Required fields are also checked independently, never hidden by optional groups.
    incomplete_fields = tuple(
        spec.id
        for spec in schema.fields
        if spec.required and not is_complete(spec, fields[spec.id], fields)
    )
    required_fields_ready = not incomplete_fields
    covered_blockers = {
        key for group in required if group.status != "completed" for key in group.field_ids
    }
    blockers = tuple(group.id for group in required if group.status != "completed") + tuple(
        "field:" + key for key in incomplete_fields if key not in covered_blockers
    )
    return tuple(groups), Progress(
        completed=completed,
        total=len(required),
        percent=completed * 100 // len(required) if required else 100,
        fields_ready=required_fields_ready,
        ready_for_review=not blockers and required_fields_ready,
        blockers=blockers,
    )


def update_fields(
    schema: FormSchema,
    current: dict[str, FieldState],
    field_id: str,
    value: FieldValue,
    *,
    not_applicable: bool = False,
) -> dict[str, FieldState]:
    spec = field_spec(schema, field_id)
    applicable = condition_value(spec.applicable_when, current)
    if not_applicable:
        if not spec.allow_not_applicable or applicable is not False:
            raise invalid("claim_not_applicable_forbidden")
        next_state = FieldState(
            value=None, status="not_applicable", revision=current[field_id].revision + 1
        )
    else:
        if value is not None and applicable is False:
            raise invalid("claim_field_inapplicable")
        validate_value(spec, value)
        next_state = FieldState(
            value=value,
            status="pending" if value is None else "awaiting_confirmation",
            revision=current[field_id].revision + 1,
        )
    result = dict(current)
    result[field_id] = next_state
    # Invalidate every transitive dependent when its controlling value changes, even
    # if the final boolean applicability remains equal. All changes share one commit.
    changed = {field_id} if current[field_id].value != value or not_applicable else set()
    pending = set(changed)
    while pending:
        parent = pending.pop()
        for dependent in schema.fields:
            condition = dependent.applicable_when
            if condition and condition.field_id == parent and dependent.id not in changed:
                old = result[dependent.id]
                result[dependent.id] = FieldState(revision=old.revision + 1)
                changed.add(dependent.id)
                pending.add(dependent.id)
    return result
