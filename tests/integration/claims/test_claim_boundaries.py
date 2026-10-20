"""Receipt races, pinned policy, failure atomicity and runtime association boundaries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from tests.integration.claims.test_claims import endpoint, register, write

from xymphony_api.claims.contracts import FormSchema, Registration
from xymphony_api.claims.fixtures import motor_schema
from xymphony_api.claims.models import ClaimOperationRow, ClaimRequestRow, ClaimSessionRow
from xymphony_api.claims.service import ClaimService
from xymphony_api.errors import AppError
from xymphony_api.models import AgentRow, AgentVersionRow, ProjectRow, SessionRow


def test_injected_receipt_failure_rolls_back_entire_registration(
    client, project_id, test_engine, monkeypatch
):
    original = ClaimService._receipt

    def fail_after_receipt(*args, **kwargs):
        original(*args, **kwargs)
        raise AppError(
            code="test_transaction_failure", message="Injected test failure", status_code=503
        )

    monkeypatch.setattr(ClaimService, "_receipt", fail_after_receipt)
    response = register(client, project_id)
    assert response.status_code == 503
    with Session(test_engine) as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ClaimRequestRow)
                .where(ClaimRequestRow.project_id == UUID(project_id))
            )
            == 0
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ClaimOperationRow)
                .where(ClaimOperationRow.project_id == UUID(project_id))
            )
            == 0
        )


def test_same_key_concurrent_registration_executes_once(test_engine, identity, project_id):
    barrier = Barrier(2)
    key = uuid4().hex
    body = Registration(
        requester_name="Idempotent Fiction",
        contact_phone="+14155550128",
        assistance_mode="immediate",
    )

    def create(_):
        with Session(test_engine) as sql:
            barrier.wait(timeout=10)
            result = ClaimService(sql, UUID(project_id), identity[0]).register(body, key)
            sql.commit()
            return result.model_dump(mode="json")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, range(2)))
    assert results[0] == results[1]
    with Session(test_engine) as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(ClaimRequestRow)
                .where(ClaimRequestRow.project_id == UUID(project_id))
            )
            == 1
        )


def fill_fields(client, base, result):
    values = {
        "policyNumber": "AUTO-FICTION",
        "claimantName": "Fictional Person",
        "contactNumber": "+14155550128",
        "incidentDate": "2026-10-01",
        "incidentType": "Vehicle collision",
        "incidentDescription": "A fictional incident for deterministic intake testing.",
        "incidentLocation": "Fictional Oak Street",
        "estimatedDamageAmount": "1250.10",
        "hasOtherParty": False,
    }
    for field, value in values.items():
        proposed = write(client, base, result, field, value)
        assert proposed.status_code == 200, proposed.text
        result = proposed.json()
        spec = next(
            f for f in result["snapshot"]["form"]["definition"]["fields"] if f["id"] == field
        )
        if spec["confirmation_required"]:
            confirmed = write(client, base, result, field, suffix="/confirm")
            assert confirmed.status_code == 200, confirmed.text
            result = confirmed.json()
    return write(client, base, result, "otherPartyDetails", suffix="/not-applicable").json()


def test_complete_fields_still_require_document_evidence(client, project_id):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    result = fill_fields(client, base, result)
    form = result["snapshot"]["form"]
    assert form["progress"]["fields_ready"]
    assert not form["progress"]["ready_for_review"]
    assert form["progress"]["blockers"] == ["photos"]
    groups = {g["id"]: g for g in form["requirements"]}
    assert groups["police_report"]["status"] == "not_applicable"
    assert groups["photos"]["status"] == "pending"
    assert all(g["status"] == "completed" for g in groups.values() if g["kind"] == "fields")
    assert result["snapshot"]["claim"]["status"] == "registered"
    # Metadata receipts do not repeat field values or contact information.
    assert "contact_phone" not in result["operation"]["change"]
    assert all("value" not in change for change in result["operation"]["change"]["fields"])


def test_new_schema_version_preserves_old_claim_and_revision_bound_finalization(
    client, project_id, monkeypatch
):
    old = register(client, project_id).json()
    definition = motor_schema().model_dump(mode="json")
    definition["version"] = 2
    # Test-only explicit policy without document requirements: never change the real fixture.
    definition["requirements"] = [group for group in definition["requirements"] if group["fields"]]
    test_schema = FormSchema.model_validate(definition)
    monkeypatch.setattr("xymphony_api.claims.service.motor_schema", lambda: test_schema)
    result = register(client, project_id).json()
    assert result["snapshot"]["form"]["schema_version"] == 2
    assert client.get(endpoint(project_id, old)).json() == old["snapshot"]
    base = endpoint(project_id, result)
    result = fill_fields(client, base, result)
    assert result["snapshot"]["form"]["progress"]["ready_for_review"]

    def transition(target, state):
        return client.post(
            base + "/transitions",
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "expected_claim_revision": state["snapshot"]["claim"]["revision"],
                "target": target,
            },
        )

    result = transition("in_progress", result).json()
    ready = transition("ready_for_review", result)
    assert ready.status_code == 200
    result = ready.json()
    old_ready = result
    result = write(client, base, result, "incidentLocation", "A corrected fictional street").json()
    assert result["snapshot"]["claim"]["status"] == "in_progress"
    assert transition("completed", old_ready).status_code == 409
    result = write(client, base, result, "incidentLocation", suffix="/confirm").json()
    result = transition("ready_for_review", result).json()
    completed = transition("completed", result)
    assert completed.status_code == 200, completed.text
    assert completed.json()["snapshot"]["claim"]["completed_at"] is not None
    assert (
        write(
            client, base, completed.json(), "incidentLocation", "Other fictional street"
        ).status_code
        == 409
    )


def test_confirmation_rejects_stale_review_and_forged_customer_provenance(client, project_id):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    old = {"expected_form_revision": 1, "expected_field_revision": 1}
    corrected = write(
        client, base, result, "claimantName", "Another Fictional Name", action="corrected"
    )
    assert corrected.status_code == 200
    response = client.post(
        base + "/form/fields/claimantName/confirm",
        json=old,
        headers={"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 409
    form = corrected.json()["snapshot"]["form"]
    for forged in ({"source": "customer"}, {"actor_id": str(uuid4())}, {"value": "other"}):
        response = client.post(
            base + "/form/fields/claimantName/confirm",
            headers={"Idempotency-Key": uuid4().hex},
            json={
                "expected_form_revision": form["form_revision"],
                "expected_field_revision": form["fields"]["claimantName"]["revision"],
                **forged,
            },
        )
        assert response.status_code == 422


def test_runtime_binding_is_optional_unique_and_project_scoped(
    client, project_id, db_session, identity, test_engine
):
    project = db_session.get(ProjectRow, UUID(project_id))
    other = ProjectRow(
        organization_id=project.organization_id, name="Sibling project", slug=uuid4().hex
    )
    db_session.add(other)
    db_session.flush()

    def runtime(project_row):
        agent = AgentRow(
            organization_id=project_row.organization_id,
            project_id=project_row.id,
            name="Fictional session binding fixture",
        )
        db_session.add(agent)
        db_session.flush()
        version = AgentVersionRow(
            organization_id=project_row.organization_id,
            project_id=project_row.id,
            agent_id=agent.id,
            version_n=1,
            status="published",
            instructions="Test",
            llm={},
            stt={},
            tts={},
            config_hash="a" * 64,
        )
        db_session.add(version)
        db_session.flush()
        row = SessionRow(
            organization_id=project_row.organization_id,
            project_id=project_row.id,
            agent_id=agent.id,
            agent_version_id=version.id,
            config_hash=version.config_hash,
            status="initializing",
            created_by=identity[0],
        )
        db_session.add(row)
        db_session.flush()
        return row.id

    local_runtime, foreign_runtime = runtime(project), runtime(other)
    db_session.commit()
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    bad = client.post(
        base + "/sessions",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": 1, "runtime_session_id": str(foreign_runtime)},
    )
    assert bad.status_code == 404
    good = client.post(
        base + "/sessions",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": 1, "runtime_session_id": str(local_runtime)},
    )
    assert good.status_code == 201, good.text
    result = good.json()
    attempt = result["claim_session"]
    assert attempt["runtime_session_id"] == str(local_runtime)
    assert attempt["claim_session_id"] != str(local_runtime)
    assert client.get(base + "/sessions/" + attempt["claim_session_id"]).json() == attempt
    duplicate = client.post(
        base + "/sessions",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "expected_claim_revision": result["snapshot"]["claim"]["revision"],
            "runtime_session_id": str(local_runtime),
        },
    )
    assert duplicate.status_code == 409
    # Direct SQL cannot bypass the new table's runtime-project constraint either.
    with pytest.raises(IntegrityError), Session(test_engine) as sql:
        sql.add(
            ClaimSessionRow(
                project_id=UUID(project_id),
                claim_id=UUID(result["snapshot"]["claim"]["claim_id"]),
                runtime_session_id=foreign_runtime,
                attempt_number=2,
                status="pending",
                revision=1,
            )
        )
        sql.flush()
