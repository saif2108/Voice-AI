"""Pure form/schema contracts: no database, media or provider dependencies."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from xymphony_api.claims.contracts import (
    Condition,
    Confirmation,
    FieldSpec,
    FieldState,
    FieldUpdate,
    FormSchema,
    Registration,
    RequirementSpec,
)
from xymphony_api.claims.fixtures import motor_schema
from xymphony_api.claims.form_engine import (
    condition_value,
    evaluate,
    is_complete,
    update_fields,
    validate_value,
    value_hash,
)
from xymphony_api.errors import AppError


@pytest.mark.parametrize(
    "changes",
    [
        {"requester_name": " "},
        {"requester_name": "Person\nName"},
        {"contact_phone": "555"},
        {"contact_phone": "+01234567890"},
        {"claim_type": "invented"},
        {"assistance_mode": "scheduled"},
        {"timezone": "UTC"},
        {"status": "completed"},
        {"revision": 9},
    ],
)
def test_registration_rejects_invalid_or_authoritative_fields(changes):
    with pytest.raises(ValidationError):
        Registration.model_validate(
            {
                "requester_name": "Demo Person",
                "contact_phone": "+14155550128",
                "assistance_mode": "immediate",
                **changes,
            }
        )


def test_scheduled_registration_requires_valid_zone_and_aware_time():
    data = {
        "requester_name": "Demo",
        "contact_phone": "+14155550128",
        "assistance_mode": "scheduled",
        "timezone": "Asia/Riyadh",
        "scheduled_at": datetime.now(UTC) + timedelta(days=1),
    }
    assert Registration.model_validate(data).timezone == "Asia/Riyadh"
    with pytest.raises(ValidationError):
        Registration.model_validate({**data, "timezone": "invented/no-zone"})
    with pytest.raises(ValidationError):
        Registration.model_validate({**data, "scheduled_at": "2030-01-01T12:00:00"})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("estimatedDamageAmount", 12.50),
        ("estimatedDamageAmount", "12.999"),
        ("estimatedDamageAmount", "-1"),
        ("estimatedDamageAmount", "1e3"),
        ("estimatedDamageAmount", "01"),
        ("estimatedDamageAmount", " 12"),
        ("incidentDate", "2026-02-30"),
        ("incidentDate", "20261011"),
        ("incidentType", "Unknown"),
        ("claimantName", ""),
        ("claimantName", "  "),
        ("hasOtherParty", "false"),
        ("contactNumber", "555-1234"),
        ("incidentDescription", "short"),
    ],
)
def test_invalid_field_values(field, value):
    spec = next(f for f in motor_schema().fields if f.id == field)
    with pytest.raises(AppError) as failure:
        validate_value(spec, value)
    assert failure.value.code == "claim_invalid_value"


@pytest.mark.parametrize("value", ["2026-11-20", "2024-02-29"])
def test_incident_date_accepts_canonical_iso_and_leap_day(value):
    spec = next(f for f in motor_schema().fields if f.id == "incidentDate")
    validate_value(spec, value)


@pytest.mark.parametrize("value", ["20th November 2026", "2026-11", "11/20/2026", "2026-02-30"])
def test_incident_date_rejects_noncanonical_approximate_or_invalid_dates(value):
    spec = next(f for f in motor_schema().fields if f.id == "incidentDate")
    with pytest.raises(AppError) as failure:
        validate_value(spec, value)
    assert failure.value.code == "claim_invalid_value"


@pytest.mark.parametrize("amount", ["0", "0.10", "2450.00", "999999999999.99"])
def test_money_remains_exact_decimal_text(amount):
    schema = motor_schema()
    initial = {f.id: FieldState() for f in schema.fields}
    result = update_fields(schema, initial, "estimatedDamageAmount", amount)
    assert result["estimatedDamageAmount"].value == amount
    assert result["estimatedDamageAmount"].confirmation is None
    assert result["estimatedDamageAmount"].status == "awaiting_confirmation"


def test_missing_clear_empty_and_not_applicable_have_distinct_meanings():
    with pytest.raises(ValidationError):
        FieldUpdate(action="corrected", expected_form_revision=1, expected_field_revision=1)
    schema = motor_schema()
    initial = {f.id: FieldState() for f in schema.fields}
    initial["hasOtherParty"] = FieldState(value=False, status="awaiting_confirmation")
    cleared = update_fields(schema, initial, "incidentLocation", None)
    assert cleared["incidentLocation"].status == "pending"
    with pytest.raises(AppError):
        update_fields(schema, initial, "incidentLocation", "")
    na = update_fields(schema, initial, "otherPartyDetails", None, not_applicable=True)
    assert na["otherPartyDetails"].status == "not_applicable"
    with pytest.raises(AppError):
        update_fields(schema, initial, "incidentLocation", None, not_applicable=True)
    with pytest.raises(AppError):
        update_fields(schema, initial, "unknown", "hello")


def test_confirmation_proof_must_match_value_revision_and_allowed_source():
    schema = motor_schema()
    spec = schema.fields[0]
    state = FieldState(value="AUTO-1", status="confirmed", revision=3)
    assert not is_complete(spec, state, {spec.id: state})
    proof = Confirmation(
        source="operator_review",
        actor_id=uuid4(),
        at=datetime.now(UTC),
        value_revision=2,
        confirmed_revision=3,
        value_hash=value_hash("AUTO-1"),
    )
    confirmed = state.model_copy(update={"confirmation": proof})
    assert is_complete(spec, confirmed, {spec.id: confirmed})
    assert not is_complete(
        spec, confirmed.model_copy(update={"value": "changed"}), {spec.id: confirmed}
    )
    assert not is_complete(spec, confirmed.model_copy(update={"revision": 4}), {spec.id: confirmed})


def test_dependencies_invalidate_confirmation_atomically_and_do_not_mutate_input():
    schema = motor_schema()
    initial = {f.id: FieldState() for f in schema.fields}
    initial["hasOtherParty"] = FieldState(value=True, status="awaiting_confirmation")
    initial["otherPartyDetails"] = FieldState(
        value="Another driver", revision=8, status="awaiting_confirmation"
    )
    updated = update_fields(schema, initial, "hasOtherParty", False)
    assert initial["otherPartyDetails"].value == "Another driver"
    assert updated["otherPartyDetails"] == FieldState(revision=9)
    assert condition_value(Condition(field_id="hasOtherParty", equals=True), updated) is False


def test_readiness_distinguishes_operator_review_and_unavailable_documents():
    schema = motor_schema()
    fields = {f.id: FieldState() for f in schema.fields}
    _, progress = evaluate(schema, fields)
    assert not progress.fields_ready and not progress.ready_for_review
    assert "photos" in progress.blockers
    # A smaller allowed schema proves that non-confirmation fields can complete,
    # without treating extraction as confirmation or hardcoding all fields required.
    small = FormSchema(
        schema_key="small",
        version=1,
        claim_type="test",
        fields=(FieldSpec(id="name", label="Name", type="string", confirmation_required=False),),
        requirements=(RequirementSpec(id="identity", label="Identity", fields=("name",)),),
    )
    groups, progress = evaluate(
        small, {"name": FieldState(value="Person", status="awaiting_confirmation")}
    )
    assert groups[0].status == "completed" and progress.ready_for_review


@pytest.mark.parametrize("kind", ["duplicate", "unknown", "cycle", "uncovered"])
def test_schema_rejects_ambiguous_or_invalid_dependencies(kind):
    schema = motor_schema().model_dump(mode="json")
    if kind == "duplicate":
        schema["fields"].append(schema["fields"][0])
    elif kind == "unknown":
        schema["fields"][0]["applicable_when"] = {"field_id": "missing", "equals": True}
    elif kind == "cycle":
        schema["fields"][0]["applicable_when"] = {"field_id": "policyNumber", "equals": True}
    else:
        schema["requirements"] = schema["requirements"][1:]
    with pytest.raises(ValidationError):
        FormSchema.model_validate(schema)


def test_wrong_numeric_types_and_client_provenance_are_rejected():
    spec = FieldSpec(id="count", label="Count", type="integer", minimum=1, maximum=3)
    for value in (True, "2", 0, 4):
        with pytest.raises(AppError):
            validate_value(spec, value)
    validate_value(spec, 2)
    with pytest.raises(ValidationError):
        FieldUpdate.model_validate(
            {
                "action": "corrected",
                "expected_form_revision": True,
                "expected_field_revision": 1,
                "value": "x",
            }
        )


def test_optional_absent_field_does_not_block_its_required_group():
    schema = FormSchema(
        schema_key="optional",
        version=1,
        claim_type="test",
        fields=(
            FieldSpec(id="name", label="Name", type="string", confirmation_required=False),
            FieldSpec(id="notes", label="Notes", type="string", required=False),
        ),
        requirements=(RequirementSpec(id="identity", label="Identity", fields=("name", "notes")),),
    )
    fields = {
        "name": FieldState(value="Person", status="awaiting_confirmation"),
        "notes": FieldState(),
    }
    assert evaluate(schema, fields)[1].ready_for_review


def test_condition_value_type_must_match_its_field():
    schema = motor_schema().model_dump(mode="json")
    schema["fields"][-1]["applicable_when"]["equals"] = "true"
    with pytest.raises(ValidationError):
        FormSchema.model_validate(schema)
