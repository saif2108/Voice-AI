from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs
from xymphony_contracts.llm import LLMRole, LLMToolCall
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse


def test_provider_rate_limit_is_actionable_without_committing_answer(
    client: TestClient, project_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class RateLimited(FakeLLMProvider):
        async def stream(self, request, *, cancel=None):
            raise ProviderError(
                code=ProviderErrorCode.RATE_LIMIT,
                message="TEST-SENSITIVE-PROVIDER-DETAIL",
                provider_key="fake",
                retryable=True,
            )
            yield  # retain the async iterator interface

    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider", lambda *_args, **_kwargs: RateLimited()
    )
    agent_id, version_id = _agent_version(client, project_id)
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages", json={"content": "Hello"}
    )
    assert response.status_code == 429
    assert response.json()["code"] == "provider_rate_limited"
    assert "TEST-SENSITIVE" not in response.text
    history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages").json()
    assert not any(item["role"] == "assistant" for item in history["items"])


def _agent_version(client: TestClient, project_id: str) -> tuple[str, str]:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Chat Agent"})
    assert agent.status_code == 201
    agent_id = agent.json()["id"]
    version = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Answer using the provided context.", **BINDING},
    )
    assert version.status_code == 201
    return agent_id, version.json()["id"]


def _publish(client: TestClient, project_id: str, agent_id: str, version_id: str) -> None:
    response = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert response.status_code == 200


def _create_session(client: TestClient, project_id: str, agent_id: str, version_id: str) -> str:
    response = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert response.status_code == 201
    return str(response.json()["id"])


def test_text_turn_invokes_runtime_and_persists_history(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = FakeLLMProvider(chunks=["Persisted ", "answer."])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_args, **_kwargs: llm)
    agent_id, version_id = _agent_version(client, project_id)
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)

    sent = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "Say hello"},
    )
    assert sent.status_code == 200
    assert sent.json() == {"role": "assistant", "content": "Persisted answer."}
    assert llm.requests[0].messages[-1].content == "Say hello"

    history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    assert history.status_code == 200
    assert [item["role"] for item in history.json()["items"]] == ["user", "assistant"]
    assert history.json()["items"][0]["parts"][0]["payload"]["text"] == "Say hello"
    assert history.json()["items"][1]["parts"][0]["payload"]["text"] == "Persisted answer."


def test_text_turn_loads_attached_knowledge_into_runtime_context(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = FakeLLMProvider(chunks=["The color is violet."])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_args, **_kwargs: llm)
    agent_id, version_id = _agent_version(client, project_id)
    knowledge_base = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Product facts"}
    ).json()
    document = client.post(
        f"/v1/knowledge-bases/{knowledge_base['id']}/documents",
        json={"name": "Color", "content": "The secret product color is violet."},
    )
    assert document.status_code == 201
    drain_jobs()
    attached = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/knowledge-bases",
        json={"knowledge_base_id": knowledge_base["id"]},
    )
    assert attached.status_code == 201
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)

    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "What is the secret product color?"},
    )
    assert response.status_code == 200
    assert "violet" in llm.requests[0].system.lower()


def test_text_turn_executes_only_persisted_version_tool_associations(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                chunks=[],
                tool_calls=(
                    LLMToolCall(
                        id="call-calculate",
                        name="calculate",
                        arguments='{"expression":"2 + 3"}',
                    ),
                ),
            ),
            FakeLLMResponse(chunks=["The result is five."]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_args, **_kwargs: llm)
    agent_id, version_id = _agent_version(client, project_id)
    tool = client.post(
        f"/v1/projects/{project_id}/tools",
        json={
            "name": "calculate",
            "description": "Evaluate a safe arithmetic expression.",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    )
    assert tool.status_code == 201
    attached = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/tools/{tool.json()['id']}"
    )
    assert attached.status_code == 201
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)

    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "What is two plus three?"},
    )
    assert response.status_code == 200
    assert response.json()["content"] == "The result is five."
    assert any(item.name == "calculate" for item in llm.requests[0].tools)
    assert any(
        item.role == LLMRole.TOOL and "5" in item.content for item in llm.requests[1].messages
    )
    history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    exchanges = history.json()["items"][1]["parts"][0]["metadata"]["tool_exchanges"]
    assert exchanges[0]["name"] == "calculate"
    assert exchanges[0]["result"]["output"] == "5"


def test_text_turn_rejects_cross_project_session(
    client: TestClient,
    project_id: str,
) -> None:
    agent_id, version_id = _agent_version(client, project_id)
    _publish(client, project_id, agent_id, version_id)
    session_id = _create_session(client, project_id, agent_id, version_id)
    another_project_id = str(UUID(int=UUID(project_id).int ^ 1))

    response = client.post(
        f"/v1/projects/{another_project_id}/sessions/{session_id}/messages",
        json={"content": "This cannot cross projects"},
    )
    assert response.status_code == 404
