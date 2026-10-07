from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from tests.integration.test_text_turn import _agent_version
from xymphony_api.errors import ConflictError
from xymphony_api.schemas import AgentVersionUpdateRequest
from xymphony_api.services import AgentService


def test_production_publish_rejects_disabled_provider_before_network(
    client, project_id, monkeypatch
):
    from types import SimpleNamespace

    agent, version = _agent_version(client, project_id)
    monkeypatch.setattr(
        "xymphony_api.config.get_settings",
        lambda: SimpleNamespace(xymphony_env="production", enabled_llm_providers=[]),
    )

    def unexpected_provider_call(**kwargs):
        pytest.fail("Disabled providers must be rejected before a network call")

    monkeypatch.setattr("xymphony_api.services.groq_model_available", unexpected_provider_call)
    response = client.post(f"/v1/projects/{project_id}/agents/{agent}/versions/{version}/publish")
    assert response.status_code == 409
    assert response.json()["code"] == "provider_disabled"
    assert (
        client.get(f"/v1/projects/{project_id}/agents/{agent}/versions/{version}").json()["status"]
        == "draft"
    )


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


def test_publication_rechecks_membership_after_provider_validation(
    client, project_id, identity, test_engine, monkeypatch
):
    from sqlalchemy import delete, select

    from xymphony_api.models import AgentVersionRow, MembershipRow

    agent, version = _agent_version(client, project_id)
    assert (
        client.patch(
            f"/v1/projects/{project_id}/agents/{agent}/versions/{version}",
            json={"llm": {"provider_key": "groq", "model": "test-model", "params": {}}},
        ).status_code
        == 200
    )
    factory = sessionmaker(bind=test_engine)

    def revoke_during_validation(**kwargs):
        with factory.begin() as sql:
            sql.execute(delete(MembershipRow).where(MembershipRow.user_id == identity[0]))
        return True

    monkeypatch.setattr("xymphony_api.services.groq_model_available", revoke_during_validation)
    response = client.post(f"/v1/projects/{project_id}/agents/{agent}/versions/{version}/publish")
    assert response.status_code == 404
    with factory() as sql:
        assert (
            sql.scalar(select(AgentVersionRow.status).where(AgentVersionRow.id == UUID(version)))
            == "draft"
        )
