"""Real HTTP + PostgreSQL acceptance without telephony or destructive fixtures."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from xymphony_api.claims.contracts import FieldUpdate, Registration
from xymphony_api.claims.models import ClaimOperationRow, ClaimRequestRow
from xymphony_api.claims.service import ClaimService
from xymphony_api.errors import AppError
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow


def register(client, project_id, key=None, **changes):
    response = client.post(
        f"/v1/projects/{project_id}/claims",
        headers={"Idempotency-Key": key or uuid4().hex},
        json={
            "requester_name": "Fictional Motor Claimant",
            "contact_phone": "+14155550128",
            "assistance_mode": "immediate",
            **changes,
        },
    )
    return response


def endpoint(project_id, result):
    return f"/v1/projects/{project_id}/claims/{result['snapshot']['claim']['claim_id']}"


def write(client, base, result, field, value=None, suffix="", **changes):
    form = result["snapshot"]["form"]
    body = {
        "expected_form_revision": form["form_revision"],
        "expected_field_revision": form["fields"][field]["revision"],
    }
    if not suffix:
        body.update(action="proposed", value=value)
    body.update(changes)
    method = client.post if suffix else client.patch
    return method(
        f"{base}/form/fields/{field}{suffix}", json=body, headers={"Idempotency-Key": uuid4().hex}
    )


def test_first_api_demonstration_persists_across_retrieval_and_attempts(client, project_id):
    response = register(client, project_id)
    assert response.status_code == 201, response.text
    result = response.json()
    base = endpoint(project_id, result)
    claim = result["snapshot"]["claim"]
    form = result["snapshot"]["form"]
    assert UUID(claim["claim_id"]) and claim["claim_reference"].startswith("CLM-")
    assert claim["schema_id"] == form["schema_id"]
    assert form["schema_version"] == 1
    assert form["form_revision"] == 1
    assert all(field["revision"] == 1 for field in form["fields"].values())
    assert form["fields"]["claimantName"]["status"] == "awaiting_confirmation"
    proposed = write(client, base, result, "incidentLocation", "Fictional Oak Street")
    assert proposed.status_code == 200, proposed.text
    result = proposed.json()
    field = result["snapshot"]["form"]["fields"]["incidentLocation"]
    assert field["status"] == "awaiting_confirmation" and field["confirmation"] is None
    confirmed = write(client, base, result, "incidentLocation", suffix="/confirm")
    assert confirmed.status_code == 200, confirmed.text
    result = confirmed.json()
    field = result["snapshot"]["form"]["fields"]["incidentLocation"]
    assert field["status"] == "confirmed"
    assert field["confirmation"]["source"] == "operator_review"
    assert field["confirmation"]["confirmed_revision"] == field["revision"]
    assert field["confirmation"]["value_revision"] == field["revision"] - 1
    assert client.get(base).json() == result["snapshot"]
    correction = write(
        client, base, result, "incidentLocation", "Corrected Fictional Road", action="corrected"
    )
    assert correction.status_code == 200
    result = correction.json()
    field = result["snapshot"]["form"]["fields"]["incidentLocation"]
    assert field["confirmation"] is None and field["status"] == "awaiting_confirmation"
    assert not result["snapshot"]["form"]["progress"]["ready_for_review"]
    reopened = client.post(
        base + "/reopen",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": result["snapshot"]["claim"]["revision"]},
    )
    assert reopened.status_code == 200
    result = reopened.json()
    for number in (1, 2):
        created = client.post(
            base + "/sessions",
            headers={"Idempotency-Key": uuid4().hex},
            json={"expected_claim_revision": result["snapshot"]["claim"]["revision"]},
        )
        assert created.status_code == 201, created.text
        result = created.json()
        assert result["claim_session"]["attempt_number"] == number
        assert result["claim_session"]["runtime_session_id"] is None
        assert result["claim_session"]["claim_id"] == claim["claim_id"]
    assert len(client.get(base + "/sessions").json()) == 2
    snapshot = client.get(base).json()
    assert snapshot["form"]["fields"]["incidentLocation"]["value"] == "Corrected Fictional Road"
    assert snapshot["claim"]["claim_id"] == claim["claim_id"]
    assert (
        client.get(f"/v1/projects/{project_id}/claim-form-schemas/{form['schema_id']}").status_code
        == 200
    )
    assert client.get(base + "/form").json() == snapshot["form"]
    assert client.get(base + "/progress").json() == snapshot["form"]["progress"]


def test_idempotency_conflicts_and_scoped_operation_retrieval(client, project_id):
    key = uuid4().hex
    first = register(client, project_id, key).json()
    assert register(client, project_id, key).json() == first
    assert register(client, project_id, key, requester_name="Different Fiction").status_code == 409
    base = endpoint(project_id, first)
    operation_id = first["operation"]["operation_id"]
    assert client.get(base + "/operations/" + operation_id).json() == first
    assert len(client.get(base + "/operations").json()) == 1
    form = first["snapshot"]["form"]
    body = {
        "action": "corrected",
        "value": "A new fictional place",
        "expected_form_revision": 1,
        "expected_field_revision": 1,
    }
    headers = {"Idempotency-Key": uuid4().hex}
    url = base + "/form/fields/incidentLocation"
    applied = client.patch(url, headers=headers, json=body)
    assert applied.status_code == 200
    assert client.patch(url, headers=headers, json=body).json() == applied.json()
    different = client.patch(url, headers=headers, json={**body, "value": "Different"})
    assert different.status_code == 409
    stale = client.patch(url, headers={"Idempotency-Key": uuid4().hex}, json=body)
    assert stale.status_code == 409
    assert stale.json()["code"] == "claim_revision_conflict"
    assert stale.json()["details"]["snapshot"] == applied.json()["snapshot"]
    assert form["form_revision"] == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("missingField", "value"),
        ("incidentDate", "2026-02-30"),
        ("estimatedDamageAmount", 10.2),
        ("estimatedDamageAmount", "10.222"),
        ("incidentLocation", ""),
        ("hasOtherParty", 1),
    ],
)
def test_validation_does_not_partially_persist(client, project_id, field, value):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    response = client.patch(
        base + "/form/fields/" + field,
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "action": "proposed",
            "value": value,
            "expected_form_revision": 1,
            "expected_field_revision": 1,
        },
    )
    assert response.status_code == 422
    assert client.get(base).json() == result["snapshot"]
    assert len(client.get(base + "/operations").json()) == 1


def test_money_clear_dependency_and_document_progress(client, project_id):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    response = write(client, base, result, "estimatedDamageAmount", "2450.10")
    assert response.status_code == 200
    result = response.json()
    assert result["snapshot"]["form"]["fields"]["estimatedDamageAmount"]["value"] == "2450.10"
    response = write(client, base, result, "estimatedDamageAmount", None, action="corrected")
    result = response.json()
    assert result["snapshot"]["form"]["fields"]["estimatedDamageAmount"]["status"] == "pending"
    assert write(client, base, result, "incidentLocation", suffix="/confirm").status_code == 409
    assert write(client, base, result, "policyNumber", suffix="/not-applicable").status_code == 422
    assert (
        write(client, base, result, "otherPartyDetails", suffix="/not-applicable").status_code
        == 422
    )
    result = write(client, base, result, "hasOtherParty", False).json()
    result = write(client, base, result, "otherPartyDetails", suffix="/not-applicable").json()
    assert result["snapshot"]["form"]["fields"]["otherPartyDetails"]["status"] == "not_applicable"
    changed = write(client, base, result, "hasOtherParty", True).json()
    assert changed["snapshot"]["form"]["fields"]["otherPartyDetails"]["status"] == "pending"
    assert {f["field_id"] for f in changed["operation"]["change"]["fields"]} == {
        "hasOtherParty",
        "otherPartyDetails",
    }
    assert "photos" in changed["snapshot"]["form"]["progress"]["blockers"]


def test_authority_fields_and_missing_keys_are_not_accepted(client, project_id):
    for key, value in (("status", "completed"), ("actor_id", str(uuid4())), ("progress", 100)):
        assert register(client, project_id, **{key: value}).status_code == 422
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    body = {
        "action": "proposed",
        "value": "A fictional road",
        "expected_form_revision": 1,
        "expected_field_revision": 1,
    }
    for extra in (
        {"status": "confirmed"},
        {"revision": 99},
        {"confirmation": {}},
        {"actor_id": str(uuid4())},
        {"progress": 100},
    ):
        response = client.patch(
            base + "/form/fields/incidentLocation",
            json={**body, **extra},
            headers={"Idempotency-Key": uuid4().hex},
        )
        assert response.status_code == 422
    assert client.patch(base + "/form/fields/incidentLocation", json=body).status_code == 422
    assert client.get(base).json() == result["snapshot"]


def test_roles_and_cross_project_access(client, db_session, identity, project_id):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    org = OrganizationRow(name="Other Claims Tenant", slug=uuid4().hex)
    db_session.add(org)
    db_session.flush()
    project = ProjectRow(organization_id=org.id, name="Other", slug=uuid4().hex)
    db_session.add(project)
    db_session.commit()
    cross = base.replace(project_id, str(project.id))
    assert client.get(cross).status_code == 404
    assert (
        client.post(
            cross + "/reopen",
            headers={"Idempotency-Key": uuid4().hex},
            json={"expected_claim_revision": 1},
        ).status_code
        == 404
    )
    # Membership to another project still cannot expose the first project's claim.
    db_session.add(MembershipRow(organization_id=org.id, user_id=identity[0], role="owner"))
    db_session.commit()
    assert client.get(cross).status_code == 404
    membership = db_session.scalar(
        select(MembershipRow).where(
            MembershipRow.user_id == identity[0], MembershipRow.organization_id != org.id
        )
    )
    membership.role = "developer"
    db_session.commit()
    assert write(client, base, result, "claimantName", suffix="/confirm").status_code == 403
    membership.role = "viewer"
    db_session.commit()
    assert client.get(base).status_code == 200
    assert write(client, base, result, "incidentLocation", "A fictional road").status_code == 403
    client.headers.pop("Authorization")
    assert client.get(base).status_code == 401


def test_claim_and_attempt_lifecycles_are_separate(client, project_id):
    result = register(client, project_id).json()
    base = endpoint(project_id, result)
    assert (
        client.post(
            base + "/transitions",
            headers={"Idempotency-Key": uuid4().hex},
            json={"expected_claim_revision": 1, "target": "completed"},
        ).status_code
        == 409
    )
    result = client.post(
        base + "/reopen",
        headers={"Idempotency-Key": uuid4().hex},
        json={"expected_claim_revision": 1},
    ).json()
    for number in (1, 2):
        result = client.post(
            base + "/sessions",
            headers={"Idempotency-Key": uuid4().hex},
            json={"expected_claim_revision": result["snapshot"]["claim"]["revision"]},
        ).json()
        attempt_id = result["claim_session"]["claim_session_id"]
        assert result["claim_session"]["attempt_number"] == number
        for target in ("in_progress", "disconnected"):
            response = client.post(
                base + "/sessions/" + attempt_id + "/transitions",
                headers={"Idempotency-Key": uuid4().hex},
                json={
                    "expected_claim_revision": result["snapshot"]["claim"]["revision"],
                    "expected_attempt_revision": result["claim_session"]["revision"],
                    "target": target,
                },
            )
            assert response.status_code == 200, response.text
            result = response.json()
        assert result["snapshot"]["claim"]["status"] == "in_progress"
    response = client.post(
        base + "/transitions",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "expected_claim_revision": result["snapshot"]["claim"]["revision"],
            "target": "ready_for_review",
        },
    )
    assert response.status_code == 409 and response.json()["code"] == "claim_not_ready"
    cancelled = client.post(
        base + "/transitions",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "expected_claim_revision": result["snapshot"]["claim"]["revision"],
            "target": "cancelled",
        },
    )
    assert cancelled.status_code == 200
    result = cancelled.json()
    assert write(client, base, result, "incidentLocation", "A fictional road").status_code == 409
    assert (
        client.post(
            base + "/reopen",
            headers={"Idempotency-Key": uuid4().hex},
            json={"expected_claim_revision": result["snapshot"]["claim"]["revision"]},
        ).status_code
        == 409
    )


def test_future_preference_is_not_a_scheduled_call(client, project_id):
    response = register(
        client,
        project_id,
        assistance_mode="scheduled",
        scheduled_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(),
        timezone="Asia/Riyadh",
    )
    assert response.status_code == 201
    result = response.json()
    assert result["snapshot"]["claim"]["status"] == "registered"
    assert (
        register(
            client,
            project_id,
            assistance_mode="scheduled",
            scheduled_at="2000-01-01T00:00:00Z",
            timezone="UTC",
        ).status_code
        == 422
    )


def test_schema_immutability_and_upgrade_preservation(client, project_id, test_engine):
    result = register(client, project_id).json()
    with test_engine.connect() as sql:
        assert (
            sql.scalar(text("SELECT version_num FROM alembic_version"))
            == "0037_claim_handoffs"
        )
        assert (
            sql.scalar(
                text("SELECT count(*) FROM organizations WHERE slug='claims-upgrade-baseline'")
            )
            == 1
        )
    with pytest.raises(IntegrityError), test_engine.begin() as sql:
        sql.execute(
            text("UPDATE claim_form_schemas SET version=version+1 WHERE id=:id"),
            {"id": UUID(result["snapshot"]["form"]["schema_id"])},
        )
    assert client.get(endpoint(project_id, result)).json() == result["snapshot"]


def test_rollback_does_not_leave_a_claim_or_receipt(test_engine, identity, project_id):
    with Session(test_engine) as sql:
        store = ClaimService(sql, UUID(project_id), identity[0])
        result = store.register(
            Registration(
                requester_name="Rollback Fiction",
                contact_phone="+14155550128",
                assistance_mode="immediate",
            ),
            uuid4().hex,
        )
        claim_id = result.snapshot.claim.claim_id
        sql.rollback()  # Simulates a unit-of-work failure after all writes, before commit.
    with Session(test_engine) as sql:
        assert sql.get(ClaimRequestRow, claim_id) is None
        assert not sql.scalar(
            select(ClaimOperationRow.id).where(ClaimOperationRow.claim_id == claim_id)
        )


def test_concurrent_writers_cannot_silently_rebase(client, project_id, identity, test_engine):
    result = register(client, project_id).json()
    claim_id = UUID(result["snapshot"]["claim"]["claim_id"])
    barrier = Barrier(2)

    def write_in_transaction(value):
        with Session(test_engine, expire_on_commit=False) as sql:
            barrier.wait(timeout=10)
            try:
                response = ClaimService(sql, UUID(project_id), identity[0]).mutate_field(
                    claim_id,
                    "incidentLocation",
                    FieldUpdate(
                        action="corrected",
                        value=value,
                        expected_form_revision=1,
                        expected_field_revision=1,
                    ),
                    uuid4().hex,
                    "corrected",
                )
                sql.commit()
                return "saved", response.snapshot.form.fields["incidentLocation"].value
            except AppError as exc:
                sql.rollback()
                return exc.code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(
            pool.map(write_in_transaction, ["First fictional street", "Second fictional street"])
        )
    assert sorted(outcome[0] for outcome in outcomes) == ["claim_revision_conflict", "saved"]
    final = client.get(endpoint(project_id, result)).json()
    assert final["form"]["form_revision"] == 2
    winner = next(value for code, value in outcomes if code == "saved")
    assert final["form"]["fields"]["incidentLocation"]["value"] == winner
    assert len(client.get(endpoint(project_id, result) + "/operations").json()) == 2
