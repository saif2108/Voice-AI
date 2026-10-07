from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from tests.integration.test_deployments import _version
from xymphony_api.models import WorkerAssignmentRow
from xymphony_api.worker_coordination import WorkerCoordinator


def session(client: TestClient, project_id: str) -> dict:
    agent_id = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Fencing"}).json()[
        "id"
    ]
    version = _version(client, project_id, agent_id)
    return client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent_id,
            "agent_version_id": version,
        },
    ).json()


def test_simultaneous_claim_and_stale_writer_rejection(
    client: TestClient,
    project_id: str,
    test_engine: Engine,
) -> None:
    data = session(client, project_id)
    session_id = UUID(data["id"])
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    coordinator = WorkerCoordinator(factory)
    workers = [
        coordinator.register(
            organization_id=UUID(data["organization_id"]),
            project_id=UUID(project_id),
            identity=name,
        )
        for name in ("one", "two")
    ]
    barrier = Barrier(2)

    def claim(worker_id: UUID) -> bool:
        barrier.wait(timeout=5)
        return coordinator.claim(worker_id, session_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, workers))
    assert sum(results) == 1
    winner = workers[results.index(True)]
    loser = workers[results.index(False)]
    generation = coordinator.generation(winner, session_id)
    with factory.begin() as sql:
        coordinator.assert_owner(sql, winner, session_id, generation)
        row = sql.get(WorkerAssignmentRow, session_id)
        row.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert coordinator.claim(loser, session_id)
    assert coordinator.generation(loser, session_id) == generation + 1
    with factory.begin() as sql:
        with pytest.raises(RuntimeError, match="ownership lost"):
            coordinator.assert_owner(sql, winner, session_id, generation)
    coordinator.release(winner, session_id, generation)
    assert coordinator.owns(loser, session_id, generation + 1)
    assert not coordinator.heartbeat(winner, session_id, generation)


def test_process_capacity_and_drain(
    client: TestClient,
    project_id: str,
    test_engine: Engine,
) -> None:
    first, second = session(client, project_id), session(client, project_id)
    coordinator = WorkerCoordinator(sessionmaker(bind=test_engine, expire_on_commit=False))
    process_id = coordinator.register_process(identity="process", capacity=1)
    worker = coordinator.register(
        organization_id=UUID(first["organization_id"]),
        project_id=UUID(project_id),
        identity="project-slot",
        process_id=process_id,
        capacity=2,
    )
    assert (
        coordinator.register(
            organization_id=UUID(first["organization_id"]),
            project_id=UUID(project_id),
            identity="same-process",
            process_id=process_id,
        )
        == worker
    )
    assert coordinator.claim(worker, UUID(first["id"]))
    assert not coordinator.claim(worker, UUID(second["id"]))
    coordinator.release(worker, UUID(first["id"]), 1)
    assert coordinator.heartbeat_process(process_id, draining=True)
    assert not coordinator.claim(worker, UUID(second["id"]))


def test_expired_process_fails_assignment_guard_and_heartbeat(client, project_id, test_engine):
    from xymphony_api.models import WorkerProcessRow

    data = session(client, project_id)
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    coordinator = WorkerCoordinator(factory)
    process = coordinator.register_process(identity="expired", capacity=1)
    worker = coordinator.register(
        organization_id=UUID(data["organization_id"]),
        project_id=UUID(project_id),
        identity="owned",
        process_id=process,
    )
    session_id = UUID(data["id"])
    assert coordinator.claim(worker, session_id)
    with factory.begin() as sql:
        sql.get(WorkerProcessRow, process).lease_expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    assert not coordinator.heartbeat(worker, session_id, 1)
    with factory.begin() as sql:
        with pytest.raises(RuntimeError, match="process ownership lost"):
            coordinator.assert_owner(sql, worker, session_id, 1)
