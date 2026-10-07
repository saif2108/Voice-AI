from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from tests.integration.test_text_turn import _agent_version
from xymphony_api.errors import ConflictError
from xymphony_api.schemas import AgentVersionUpdateRequest
from xymphony_api.services import AgentService


def test_edit_publish_serialization(
    client: TestClient, project_id: str, test_engine: Engine
) -> None:
    agent, version = _agent_version(client, project_id)
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    barrier = Barrier(2)

    def publish():
        with factory() as sql:
            barrier.wait(timeout=5)
            result = AgentService(sql).publish_version(UUID(project_id), UUID(agent), UUID(version))
            sql.commit()
            return result

    def edit():
        with factory.begin() as sql:
            barrier.wait(timeout=5)
            try:
                return AgentService(sql).update_version(
                    UUID(project_id),
                    UUID(agent),
                    UUID(version),
                    AgentVersionUpdateRequest(instructions="Concurrent edit"),
                )
            except ConflictError:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        published = pool.submit(publish)
        edited = pool.submit(edit)
        try:
            result = published.result(timeout=10)
        except ConflictError:
            # Edit won during provider validation; explicit retry validates the new draft.
            with factory() as sql:
                result = AgentService(sql).publish_version(
                    UUID(project_id), UUID(agent), UUID(version)
                )
                sql.commit()
        edited.result(timeout=10)
    current = client.get(f"/v1/projects/{project_id}/agents/{agent}/versions/{version}").json()
    assert current["status"] == "published"
    assert current["config_hash"] == result.config_hash
    assert (
        client.patch(
            f"/v1/projects/{project_id}/agents/{agent}/versions/{version}",
            json={"instructions": "late write"},
        ).status_code
        == 409
    )
