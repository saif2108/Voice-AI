import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import BINDING


def _create_agent(client: TestClient, project_id: str) -> str:
    response = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Configured"})
    assert response.status_code == 201
    return str(response.json()["id"])


def test_create_and_get_version(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Be helpful.",
            "personality": "calm",
            **BINDING,
        },
    )
    assert created.status_code == 201
    version = created.json()
    assert version["agent_id"] == agent_id
    assert version["version_n"] == 1
    assert version["status"] == "draft"
    assert version["config_hash"]
    assert version["llm"]["provider_key"] == "openai_compatible"
    assert "api_key" not in version["llm"]

    fetched = client.get(f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["instructions"] == "Be helpful."

    listed = client.get(f"/v1/projects/{project_id}/agents/{agent_id}/versions")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1


def test_patch_draft_version(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "One", **BINDING},
    )
    version_id = created.json()["id"]
    original_hash = created.json()["config_hash"]
    patched = client.patch(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}",
        json={"instructions": "Two"},
    )
    assert patched.status_code == 200
    assert patched.json()["instructions"] == "Two"
    assert patched.json()["config_hash"] != original_hash
    assert patched.json()["version_n"] == 1


def test_secret_params_rejected(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    payload = {
        "instructions": "Hi",
        "llm": {"provider_key": "openai_compatible", "model": "x", "params": {"api_key": "sk"}},
        "stt": BINDING["stt"],
        "tts": BINDING["tts"],
    }
    response = client.post(f"/v1/projects/{project_id}/agents/{agent_id}/versions", json=payload)
    assert response.status_code == 422


def test_published_version_cannot_be_patched(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Live", **BINDING},
    )
    version_id = created.json()["id"]
    published = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert published.json()["published_at"] is not None

    patched = client.patch(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}",
        json={"instructions": "Mutated"},
    )
    assert patched.status_code == 409
    assert patched.json()["code"] == "conflict_published_immutable"

    fetched = client.get(f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}")
    assert fetched.json()["instructions"] == "Live"


def test_groq_version_cannot_publish_unavailable_model(
    client: TestClient, project_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr("xymphony_api.services.groq_model_available", lambda **_: False)
    agent_id = _create_agent(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Be helpful.",
            **{**BINDING, "llm": {"provider_key": "groq", "model": "unavailable-model"}},
        },
    )
    assert created.status_code == 201
    version_id = created.json()["id"]
    rejected = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "groq_model_unavailable"
    assert client.get(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}"
    ).json()["status"] == "draft"


def test_second_version_increments(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    first = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "v1", **BINDING},
    )
    second = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "v2", **BINDING},
    )
    assert first.json()["version_n"] == 1
    assert second.json()["version_n"] == 2


def test_new_draft_inherits_published_knowledge_and_tools(
    client: TestClient, project_id: str
) -> None:
    agent_id = _create_agent(client, project_id)
    first = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "v1", **BINDING},
    )
    assert first.status_code == 201
    first_id = first.json()["id"]
    knowledge = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Inherited facts"}
    )
    assert knowledge.status_code == 201
    tool = client.post(
        f"/v1/projects/{project_id}/tools",
        json={"name": "calculate", "parameters": {"type": "object", "properties": {}}},
    )
    assert tool.status_code == 201
    assert client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{first_id}/knowledge-bases",
        json={"knowledge_base_id": knowledge.json()["id"]},
    ).status_code == 201
    assert client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{first_id}"
        f"/tools/{tool.json()['id']}"
    ).status_code == 201
    assert client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{first_id}/publish"
    ).status_code == 200

    second = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "v2", **BINDING},
    )
    assert second.status_code == 201
    second_id = second.json()["id"]
    knowledge_list = client.get(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{second_id}/knowledge-bases"
    )
    tool_list = client.get(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{second_id}/tools"
    )
    assert [item["id"] for item in knowledge_list.json()["items"]] == [knowledge.json()["id"]]
    assert [item["id"] for item in tool_list.json()["items"]] == [tool.json()["id"]]


def test_create_and_patch_version_with_tools(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Tools agent",
            "tools": [{"tool_name": "lookup", "enabled": True}],
            **BINDING,
        },
    )
    assert created.status_code == 201
    version = created.json()
    assert len(version["tools"]) == 1
    assert version["tools"][0]["tool_name"] == "lookup"
    assert version["tools"][0]["enabled"] is True

    # Patch tools
    version_id = version["id"]
    patched = client.patch(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}",
        json={
            "tools": [
                {"tool_name": "lookup", "enabled": False},
                {"tool_name": "calc", "enabled": True},
            ]
        },
    )
    assert patched.status_code == 200
    assert len(patched.json()["tools"]) == 2
    assert patched.json()["tools"][0]["tool_name"] == "lookup"
    assert patched.json()["tools"][0]["enabled"] is False
    assert patched.json()["tools"][1]["tool_name"] == "calc"
    assert patched.json()["tools"][1]["enabled"] is True


def test_duplicate_tools_rejected_in_api(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    response = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Dup tools",
            "tools": [
                {"tool_name": "lookup", "enabled": True},
                {"tool_name": "lookup", "enabled": False},
            ],
            **BINDING,
        },
    )
    assert response.status_code == 422


def test_tool_with_secrets_rejected_in_api(client: TestClient, project_id: str) -> None:
    agent_id = _create_agent(client, project_id)
    response = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Secret tools",
            "tools": [
                {"tool_name": "lookup", "params": {"api_key": "leak"}},
            ],
            **BINDING,
        },
    )
    assert response.status_code == 422

