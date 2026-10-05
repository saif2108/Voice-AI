from uuid import uuid4

from fastapi.testclient import TestClient


def test_dashboard_local_origin_can_call_api(client: TestClient) -> None:
    for origin in ("http://localhost:3001", "http://127.0.0.1:3001"):
        response = client.options(
            "/v1/auth/register",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_register_and_login_create_owner(client: TestClient) -> None:
    email = f"new-{uuid4().hex}@example.test"
    body = {
        "email": email,
        "password": "a-long-test-password",
        "organization_name": "New Org",
        "project_name": "New Project",
    }
    registered = client.post("/v1/auth/register", json=body)
    assert registered.status_code == 201
    assert registered.json()["role"] == "owner"
    assert registered.json()["project_id"]
    logged_in = client.post("/v1/auth/login", json={"email": email, "password": body["password"]})
    assert logged_in.status_code == 200
    assert logged_in.json()["user_id"] == registered.json()["user_id"]
    assert (
        client.post(
            "/v1/auth/login", json={"email": email, "password": "wrong-password"}
        ).status_code
        == 401
    )


def test_project_access_requires_membership_and_viewers_are_read_only(
    client: TestClient, project_id: str
) -> None:
    no_auth = client.get(f"/v1/projects/{project_id}/agents", headers={"Authorization": ""})
    assert no_auth.status_code == 401

    email = f"viewer-{uuid4().hex}@example.test"
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "a-long-test-password",
            "organization_name": "Other Org",
            "project_name": "Other Project",
        },
    ).json()
    added = client.post(
        f"/v1/projects/{project_id}/memberships", json={"email": email, "role": "viewer"}
    )
    assert added.status_code == 201
    viewer_token = registered["access_token"]
    read = client.get(
        f"/v1/projects/{project_id}/agents", headers={"Authorization": f"Bearer {viewer_token}"}
    )
    assert read.status_code == 200
    write = client.post(
        f"/v1/projects/{project_id}/agents",
        headers={"Authorization": f"Bearer {viewer_token}"},
        json={"name": "Blocked Agent"},
    )
    assert write.status_code == 403


def test_cross_tenant_project_is_not_disclosed(client: TestClient) -> None:
    response = client.get(f"/v1/projects/{uuid4()}/agents")
    assert response.status_code == 404
