from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.integration.conftest import BINDING
from xymphony_api.models import AgentVersionRow, ProjectRow, WorkerAssignmentRow, WorkerRow
from xymphony_api.worker_coordination import WorkerCoordinator


def _version(client: TestClient, project_id: str, agent_id: str) -> str:
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Answer clearly.", **BINDING},
    )
    assert created.status_code == 201
    version_id = created.json()["id"]
    published = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert published.status_code == 200
    return version_id


def test_deployment_lifecycle_pins_sessions(
    client: TestClient, project_id: str
) -> None:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Deployed"})
    assert agent.status_code == 201
    agent_id = agent.json()["id"]
    v1 = _version(client, project_id, agent_id)
    v2 = _version(client, project_id, agent_id)
    created = client.post(f"/v1/projects/{project_id}/deployments", json={
        "agent_id": agent_id, "agent_version_id": v1, "environment": "test",
    })
    assert created.status_code == 201
    deployment_id = created.json()["id"]
    path = f"/v1/projects/{project_id}/deployments/{deployment_id}"
    session_url = f"/v1/projects/{project_id}/sessions"
    assert client.post(session_url, json={"deployment_id": deployment_id}).status_code == 409
    assert client.post(f"{path}/activate").json()["status"] == "active"
    first = client.post(session_url, json={"deployment_id": deployment_id})
    assert first.status_code == 201
    assert first.json()["agent_version_id"] == v1
    assert first.json()["deployment_id"] == deployment_id
    promoted = client.post(f"{path}/promote", json={"agent_version_id": v2})
    assert promoted.status_code == 200
    assert promoted.json()["agent_version_id"] == v2
    second = client.post(session_url, json={"deployment_id": deployment_id})
    assert second.status_code == 201
    assert second.json()["agent_version_id"] == v2
    old = client.get(f"{session_url}/{first.json()['id']}")
    assert old.json()["agent_version_id"] == v1
    assert client.post(f"{path}/pause").json()["status"] == "paused"
    assert client.post(session_url, json={"deployment_id": deployment_id}).status_code == 409
    assert client.post(f"{path}/activate").status_code == 200
    rollback = client.post(f"{path}/rollback")
    assert rollback.status_code == 200
    assert rollback.json()["agent_version_id"] == v1
    third = client.post(session_url, json={"deployment_id": deployment_id})
    assert third.json()["agent_version_id"] == v1
    assert client.get(f"{path}/history").json()["items"][0]["action"] == "rollback"
    assert client.get(f"{path}/status").json()["pinned_sessions"] == 3


def test_legacy_claim_tool_version_cannot_be_deployed_or_activated(
    client: TestClient, project_id: str, test_engine: Engine
) -> None:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Legacy policy"})
    agent_id = agent.json()["id"]
    version_id = _version(client, project_id, agent_id)
    deployment = client.post(
        f"/v1/projects/{project_id}/deployments",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert deployment.status_code == 201

    # Simulate an immutable version published before the explicit-policy guard existed.
    with sessionmaker(bind=test_engine).begin() as sql:
        row = sql.get(AgentVersionRow, UUID(version_id))
        assert row is not None
        row.tools = [{"tool_name": "propose_claim_fields", "enabled": True, "params": {}}]
        row.intelligence = None

    rejected_republish = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert rejected_republish.status_code == 409
    assert rejected_republish.json()["code"] == "tool_policy_mismatch"
    assert client.get(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}"
    ).json()["status"] == "published"

    base = f"/v1/projects/{project_id}/deployments"
    rejected_create = client.post(
        base, json={"agent_id": agent_id, "agent_version_id": version_id}
    )
    assert rejected_create.status_code == 409
    assert rejected_create.json()["code"] == "tool_policy_mismatch"
    rejected_activate = client.post(f"{base}/{deployment.json()['id']}/activate")
    assert rejected_activate.status_code == 409
    assert rejected_activate.json()["code"] == "tool_policy_mismatch"
    assert client.get(f"{base}/{deployment.json()['id']}").json()["status"] == "draft"


def test_worker_claim_heartbeat_expiry_and_project_isolation(
    client: TestClient, project_id: str, db_session: Session, test_engine: Engine,
) -> None:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Worker"})
    agent_id = agent.json()["id"]
    version_id = _version(client, project_id, agent_id)
    session = client.post(f"/v1/projects/{project_id}/sessions", json={
        "agent_id": agent_id, "agent_version_id": version_id,
    }).json()
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    coordinator = WorkerCoordinator(factory)
    project_uuid = UUID(project_id)
    organization_id = UUID(session["organization_id"])
    first = coordinator.register(
        organization_id=organization_id, project_id=project_uuid, identity="first"
    )
    second = coordinator.register(
        organization_id=organization_id, project_id=project_uuid, identity="second"
    )
    foreign_project = ProjectRow(
        organization_id=organization_id, name="Other", slug=f"other-{uuid4().hex[:8]}"
    )
    db_session.add(foreign_project)
    db_session.commit()
    foreign = coordinator.register(
        organization_id=organization_id, project_id=foreign_project.id, identity="foreign"
    )
    session_id = UUID(session["id"])
    assert coordinator.claim(foreign, session_id) is False
    assert coordinator.claim(first, session_id) is True
    assert coordinator.claim(second, session_id) is False
    assert coordinator.heartbeat(first, session_id) is True
    with factory.begin() as sql:
        assignment = sql.get(WorkerAssignmentRow, session_id)
        assert assignment is not None
        assignment.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert coordinator.claim(second, session_id) is True
    assert coordinator.heartbeat(first, session_id) is False
    workers = client.get(f"/v1/projects/{project_id}/workers")
    assert workers.status_code == 200
    assert any(
        item["assigned_session_ids"] == [str(session_id)]
        for item in workers.json()["items"]
    )
    coordinator.release(second, session_id)
    with factory() as sql:
        assert sql.get(WorkerRow, second).status == "stopped"


def test_deployment_project_scope_and_viewer_rbac(client: TestClient, project_id: str) -> None:
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents", json={"name": "Access"}
    ).json()["id"]
    version_id = _version(client, project_id, agent_id)
    created = client.post(f"/v1/projects/{project_id}/deployments", json={
        "agent_id": agent_id, "agent_version_id": version_id,
    })
    assert created.status_code == 201
    deployment_id = created.json()["id"]
    assert client.get(f"/v1/projects/{uuid4()}/deployments/{deployment_id}").status_code == 404
    assert client.get(f"/v1/projects/{uuid4()}/workers").status_code == 404
    email = f"viewer-{uuid4().hex[:8]}@test.invalid"
    registered = client.post("/v1/auth/register", json={
        "email": email, "password": "a-long-test-password",
        "organization_name": "Viewer org", "project_name": "Viewer project",
    })
    assert registered.status_code == 201
    added = client.post(f"/v1/projects/{project_id}/memberships", json={
        "email": email, "role": "viewer",
    })
    assert added.status_code == 201
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    path = f"/v1/projects/{project_id}/deployments/{deployment_id}"
    assert client.get(path, headers=headers).status_code == 200
    assert client.post(f"{path}/activate", headers=headers).status_code == 403
    assert client.get(f"/v1/projects/{project_id}/workers", headers=headers).status_code == 200
