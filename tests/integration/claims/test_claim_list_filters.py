"""Claim list filters exercised through HTTP against the isolated claims SQL fixture."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from xymphony_api.claims.contracts import Registration
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.service import ClaimService
from xymphony_api.models import ProjectRow


@pytest.fixture()
def listed_claims(db_session, identity):
    actor_id, project_id = identity
    project = db_session.get(ProjectRow, project_id)
    other = ProjectRow(
        id=uuid4(),
        organization_id=project.organization_id,
        name="Other claim project",
        slug=f"claim-list-{uuid4().hex}",
    )
    db_session.add(other)
    db_session.flush()
    claims = []
    for index, (scope, name, status) in enumerate(
        [
            (project_id, "Alice Older", "registered"),
            (project_id, "Alice Cancelled", "cancelled"),
            (project_id, "Alice Newer", "registered"),
            (project_id, "Unrelated Newest", "registered"),
            (project_id, "Literal 50%_ / Path\\Name", "registered"),
            (project_id, "Literal 50XX Z PathName", "registered"),
            (other.id, "Alice Other Project 50%_ / Path\\Name", "registered"),
        ]
    ):
        result = ClaimService(db_session, scope, actor_id).register(
            Registration(
                requester_name=name, contact_phone="+14155550128", assistance_mode="immediate"
            ),
            uuid4().hex,
        )
        row = db_session.get(ClaimRequestRow, result.snapshot.claim.claim_id)
        row.status = status
        row.created_at = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=index)
        claims.append(result.snapshot.claim)
    db_session.commit()
    return claims


def claim_ids(response):
    assert response.status_code == 200, response.text
    return [claim["claim_id"] for claim in response.json()]


def test_claim_list_search_filters_before_pagination(client, project_id, listed_claims):
    url = f"/v1/projects/{project_id}/claims"
    params = {"q": "  aLiCe  ", "status": "registered", "claim_type": "motor_vehicle"}
    expected = [str(listed_claims[index].claim_id) for index in (2, 0)]
    assert claim_ids(client.get(url, params=params)) == expected
    assert claim_ids(client.get(url, params={**params, "limit": 1, "offset": 1})) == expected[1:]
    assert claim_ids(client.get(url, params={**params, "offset": 2})) == []
    assert claim_ids(client.get(url, params={"q": "alice", "status": "cancelled"})) == [
        str(listed_claims[1].claim_id)
    ]
    assert claim_ids(client.get(url, params={"status": "completed"})) == []
    assert claim_ids(client.get(url, params={"claim_type": "unsupported"})) == []
    # Keep legacy pagination and whitespace-only search behavior.
    baseline = [str(listed_claims[index].claim_id) for index in (4, 3)]
    assert claim_ids(client.get(url, params={"limit": 2, "offset": 1})) == baseline
    assert claim_ids(client.get(url, params={"q": "   ", "limit": 2, "offset": 1})) == baseline


def test_claim_list_reference_search_and_project_isolation(client, project_id, listed_claims):
    url = f"/v1/projects/{project_id}/claims"
    reference = listed_claims[0].claim_reference.lower()
    assert claim_ids(client.get(url, params={"q": reference})) == [str(listed_claims[0].claim_id)]
    assert claim_ids(client.get(url, params={"q": listed_claims[-1].claim_reference})) == []
    assert len(claim_ids(client.get(url))) == 6
    assert client.get(f"/v1/projects/{uuid4()}/claims", params={"q": "alice"}).status_code == 404
    authorization = client.headers.pop("Authorization")
    try:
        assert client.get(url, params={"q": "alice"}).status_code == 401
    finally:
        client.headers["Authorization"] = authorization


@pytest.mark.parametrize("q", ["%", "_", "/", "\\", "50%_ /", "' OR 1=1 --"])
def test_claim_list_search_is_literal(client, project_id, listed_claims, q):
    response = client.get(f"/v1/projects/{project_id}/claims", params={"q": q})
    expected = [] if q.startswith("'") else [str(listed_claims[4].claim_id)]
    assert claim_ids(response) == expected


def test_claim_list_service_legacy_positional_call(db_session, identity, listed_claims):
    actor_id, project_id = identity
    claims = ClaimService(db_session, project_id, actor_id).list_claims(2, 1)
    assert [claim.claim_id for claim in claims] == [
        listed_claims[4].claim_id,
        listed_claims[3].claim_id,
    ]


@pytest.mark.parametrize(
    "params, field",
    [
        ({"status": "invalid"}, "status"),
        ({"status": ""}, "status"),
        ({"q": "x" * 201}, "q"),
        ({"claim_type": "x" * 65}, "claim_type"),
        ({"claim_type": ""}, "claim_type"),
    ],
)
def test_claim_list_query_validation(client, project_id, params, field):
    response = client.get(f"/v1/projects/{project_id}/claims", params=params)
    assert response.status_code == 422, response.text
    assert any(error["loc"] == ["query", field] for error in response.json()["details"]["errors"])


def test_claim_list_openapi_uses_existing_status_schema(client):
    spec = client.get("/openapi.json").json()
    parameters = spec["paths"]["/v1/projects/{project_id}/claims"]["get"]["parameters"]
    by_name = {parameter["name"]: parameter for parameter in parameters}
    assert {"$ref": "#/components/schemas/ClaimStatus"} in by_name["status"]["schema"]["anyOf"]
    assert by_name["q"]["schema"]["anyOf"][0]["maxLength"] == 200
    assert by_name["claim_type"]["schema"]["anyOf"][0]["maxLength"] == 64
