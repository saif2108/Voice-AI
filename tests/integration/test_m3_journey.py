"""Exercise the M3 deployment, lease, trace, and evaluation path together."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.integration.job_helpers import drain_jobs
from tests.integration.test_deployments import _version
from xymphony_api.models import OrganizationRow, ProjectRow
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_providers.fake_llm import FakeLLMProvider


def test_m3_pinned_session_trace_evaluation_and_rollback(
    client: TestClient,
    project_id: str,
    db_session: Session,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLMProvider(chunks=["M3 smoke answer"])
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider", lambda *_args, **_kwargs: fake
    )
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents", json={"name": "M3 integrated"}
    ).json()["id"]
    v1 = _version(client, project_id, agent_id)
    v2 = _version(client, project_id, agent_id)
    base = f"/v1/projects/{project_id}"
    created = client.post(
        f"{base}/deployments",
        json={"agent_id": agent_id, "agent_version_id": v1, "environment": "test"},
    )
    assert created.status_code == 201
    deployment_id = created.json()["id"]
    deployment_url = f"{base}/deployments/{deployment_id}"
    assert client.post(f"{deployment_url}/activate").status_code == 200

    first = client.post(f"{base}/sessions", json={"deployment_id": deployment_id})
    assert first.status_code == 201
    assert first.json()["agent_version_id"] == v1
    session_id = first.json()["id"]
    coordinator = WorkerCoordinator(sessionmaker(bind=test_engine, expire_on_commit=False))
    worker_id = coordinator.register(
        organization_id=UUID(first.json()["organization_id"]),
        project_id=UUID(project_id),
        identity=f"m3-journey-{uuid4().hex[:8]}",
    )
    assert coordinator.claim(worker_id, UUID(session_id)) is True
    assert coordinator.heartbeat(worker_id, UUID(session_id)) is True
    workers = client.get(f"{base}/workers")
    assert workers.status_code == 200
    assert any(item["id"] == str(worker_id) for item in workers.json()["items"])

    turn = client.post(f"{base}/sessions/{session_id}/messages", json={"content": "Run M3 smoke"})
    assert turn.status_code == 200
    assert "M3 smoke answer" in str(turn.json())
    operations = client.get(f"{base}/execution/operations", params={"session_id": session_id})
    assert operations.status_code == 200
    assert {item["kind"] for item in operations.json()["items"]} >= {
        "agent.turn",
        "llm.call",
        "llm.provider",
    }

    dataset = client.post(f"{base}/evaluations/datasets", json={"name": "M3 integrated smoke"})
    assert dataset.status_code == 201
    dataset_id = dataset.json()["id"]
    assert (
        client.post(
            f"{base}/evaluations/datasets/{dataset_id}/cases",
            json={
                "input_text": "Run M3 smoke",
                "grader": "exact",
                "expected": {"text": "M3 smoke answer"},
            },
        ).status_code
        == 201
    )
    run = client.post(
        f"{base}/evaluations/datasets/{dataset_id}/runs",
        json={"deployment_id": deployment_id},
    )
    assert run.status_code == 202
    drain_jobs()
    completed = client.get(f"{base}/evaluations/runs/{run.json()['id']}").json()
    assert (completed["passed"], completed["failed"], completed["errors"]) == (1, 0, 0)
    results = client.get(f"{base}/evaluations/runs/{run.json()['id']}/results")
    assert results.status_code == 200
    assert results.json()["items"][0]["trace_id"]

    assert (
        client.post(f"{deployment_url}/promote", json={"agent_version_id": v2}).json()[
            "agent_version_id"
        ]
        == v2
    )
    second = client.post(f"{base}/sessions", json={"deployment_id": deployment_id})
    assert second.json()["agent_version_id"] == v2
    assert client.post(f"{deployment_url}/rollback").json()["agent_version_id"] == v1
    third = client.post(f"{base}/sessions", json={"deployment_id": deployment_id})
    assert third.json()["agent_version_id"] == v1
    assert client.get(f"{base}/sessions/{session_id}").json()["agent_version_id"] == v1
    assert client.get(f"{base}/sessions/{second.json()['id']}").json()["agent_version_id"] == v2

    foreign_org = OrganizationRow(name="Foreign", slug=f"foreign-{uuid4().hex[:8]}")
    db_session.add(foreign_org)
    db_session.flush()
    foreign_project = ProjectRow(
        organization_id=foreign_org.id,
        name="Foreign project",
        slug=f"foreign-{uuid4().hex[:8]}",
    )
    db_session.add(foreign_project)
    db_session.commit()
    foreign_base = f"/v1/projects/{foreign_project.id}"
    assert client.get(f"{foreign_base}/deployments/{deployment_id}").status_code == 404
    assert client.get(f"{foreign_base}/execution/operations").status_code == 404
    assert client.get(f"{foreign_base}/evaluations/runs/{run.json()['id']}").status_code == 404
    foreign_worker = coordinator.register(
        organization_id=foreign_org.id,
        project_id=foreign_project.id,
        identity="foreign-worker",
    )
    assert coordinator.claim(foreign_worker, UUID(session_id)) is False
    coordinator.release(worker_id, UUID(session_id))

    for role, expected_status in (("developer", 201), ("admin", 201), ("viewer", 403)):
        email = f"m3-{role}-{uuid4().hex[:8]}@test.invalid"
        registered = client.post(
            "/v1/auth/register",
            json={
                "email": email,
                "password": "a-long-test-password",
                "organization_name": f"{role} org",
                "project_name": f"{role} project",
            },
        )
        assert registered.status_code == 201
        added = client.post(f"{base}/memberships", json={"email": email, "role": role})
        assert added.status_code == 201
        response = client.post(
            f"{base}/deployments",
            headers={"Authorization": f"Bearer {registered.json()['access_token']}"},
            json={
                "agent_id": agent_id,
                "agent_version_id": v1,
                "environment": f"{role}-environment",
            },
        )
        assert response.status_code == expected_status
