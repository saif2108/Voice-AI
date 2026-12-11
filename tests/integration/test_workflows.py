from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from tests.integration.conftest import BINDING
from xymphony_api.models import WorkflowRunRow
from xymphony_providers.fake_llm import FakeLLMProvider


def _published_agent(client: TestClient, project_id: str) -> tuple[str, str]:
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Workflow Agent"})
    assert agent.status_code == 201
    agent_id = agent.json()["id"]
    version = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Follow the workflow.", **BINDING},
    )
    assert version.status_code == 201
    version_id = version.json()["id"]
    published = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
    )
    assert published.status_code == 200
    return agent_id, version_id


def _graph() -> dict[str, object]:
    return {
        "nodes": [
            {"id": "start", "type": "start", "config": {}, "position": {"x": 0, "y": 0}},
            {
                "id": "llm",
                "type": "llm",
                "config": {"prompt": "Answer ${input}"},
                "position": {"x": 150, "y": 0},
            },
            {"id": "end", "type": "end", "config": {}, "position": {"x": 300, "y": 0}},
        ],
        "edges": [
            {"id": "s-l", "source": "start", "target": "llm"},
            {"id": "l-e", "source": "llm", "target": "end"},
        ],
    }


def test_delete_unused_workflow_but_preserve_session_bound_version(
    client: TestClient, project_id: str
) -> None:
    root = f"/v1/projects/{project_id}/workflows"
    unused = client.post(root, json={"name": "Unused workflow"}).json()
    assert client.post(f"{root}/{unused['id']}/versions").status_code == 201
    assert client.delete(f"{root}/{unused['id']}").status_code == 204
    assert client.get(f"{root}/{unused['id']}").status_code == 404

    agent_id, version_id = _published_agent(client, project_id)
    bound = client.post(root, json={"name": "Bound workflow"}).json()
    draft = client.post(f"{root}/{bound['id']}/versions").json()
    path = f"{root}/{bound['id']}/versions/{draft['id']}"
    assert client.put(path, json=_graph()).status_code == 200
    assert client.post(f"{path}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent_id,
            "agent_version_id": version_id,
            "workflow_version_id": draft["id"],
        },
    )
    assert session.status_code == 201
    blocked = client.delete(f"{root}/{bound['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "workflow_in_use"
    assert client.get(f"{root}/{bound['id']}").status_code == 200


def test_workflow_versioning_and_session_execution(
    client: TestClient, project_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = FakeLLMProvider(chunks=["Workflow answer."])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    agent_id, version_id = _published_agent(client, project_id)
    root = f"/v1/projects/{project_id}/workflows"

    created = client.post(root, json={"name": "Assistance", "description": "Help users"})
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    assert client.get(root).json()["items"][0]["id"] == workflow_id
    draft = client.post(f"{root}/{workflow_id}/versions")
    assert draft.status_code == 201
    version = draft.json()
    assert version["status"] == "draft"
    invalid = client.post(f"{root}/{workflow_id}/versions/{version['id']}/validate")
    assert invalid.json()["valid"] is False
    assert client.post(f"{root}/{workflow_id}/versions/{version['id']}/publish").status_code == 409

    saved = client.put(f"{root}/{workflow_id}/versions/{version['id']}", json=_graph())
    assert saved.status_code == 200
    assert client.post(f"{root}/{workflow_id}/versions/{version['id']}/validate").json() == {
        "valid": True,
        "errors": [],
    }
    published = client.post(f"{root}/{workflow_id}/versions/{version['id']}/publish")
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert (
        client.put(f"{root}/{workflow_id}/versions/{version['id']}", json=_graph()).status_code
        == 409
    )
    next_draft = client.post(f"{root}/{workflow_id}/versions")
    assert next_draft.status_code == 201
    assert next_draft.json()["version_n"] == 2
    assert next_draft.json()["graph"] == saved.json()["graph"]

    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent_id,
            "agent_version_id": version_id,
            "workflow_version_id": version["id"],
        },
    )
    assert session.status_code == 201
    session_id = session.json()["id"]
    assert session.json()["workflow_version_id"] == version["id"]
    assert session.json()["created_by"] is not None
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "Hi"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["content"] == "Workflow answer."
    assert llm.requests[0].messages[-1].content == "Answer Hi"
    history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    assert [message["role"] for message in history.json()["items"]] == ["user", "assistant"]
    assert history.json()["items"][0]["parts"][0]["payload"]["text"] == "Hi"
    runs = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/workflow-runs")
    assert runs.status_code == 200
    assert runs.json()["items"][0]["status"] == "completed"
    assert runs.json()["items"][0]["completed_node_ids"] == ["start", "llm", "end"]

    stopped = client.post(f"/v1/projects/{project_id}/sessions/{session_id}/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "paused"
    assert (
        client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages").json()["items"]
        == history.json()["items"]
    )
    resumed = client.post(f"/v1/projects/{project_id}/sessions/{session_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["id"] == session_id
    assert resumed.json()["workflow_version_id"] == version["id"]
    continued = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "Continue"},
    )
    assert continued.status_code == 200, continued.text
    assert len(llm.requests) == 2
    assert any(message.content == "Workflow answer." for message in llm.requests[1].messages)
    updated_history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    assert len(updated_history.json()["items"]) == 4
    updated_runs = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/workflow-runs")
    assert len(updated_runs.json()["items"]) == 2

    foreign = str(uuid4())
    assert client.get(f"/v1/projects/{foreign}/workflows/{workflow_id}").status_code == 404
    assert (
        client.get(f"/v1/projects/{foreign}/sessions/{session_id}/workflow-runs").status_code == 404
    )
    assert client.get(f"{root}/{workflow_id}", headers={"Authorization": ""}).status_code == 401


def test_workflow_rag_and_tool_nodes_use_existing_runtime_components(
    client: TestClient, project_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = FakeLLMProvider(chunks=["ORCHID-FJORD-482 and 351"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    agent = client.post(
        f"/v1/projects/{project_id}/agents", json={"name": "RAG Tool Workflow Agent"}
    )
    assert agent.status_code == 201
    agent_id = agent.json()["id"]
    version = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={"instructions": "Use retrieved facts and tool output.", **BINDING},
    )
    assert version.status_code == 201
    version_id = version.json()["id"]
    kb = client.post(f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Workflow facts"})
    assert kb.status_code == 201
    document = client.post(
        f"/v1/knowledge-bases/{kb.json()['id']}/documents",
        json={
            "name": "Project fact",
            "content": "The internal project identifier is ORCHID-FJORD-482.",
        },
    )
    assert document.status_code == 201
    from tests.integration.job_helpers import drain_jobs

    drain_jobs()
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/knowledge-bases",
            json={"knowledge_base_id": kb.json()["id"]},
        ).status_code
        == 201
    )
    tool = client.post(
        f"/v1/projects/{project_id}/tools",
        json={
            "name": "calculate",
            "description": "Calculate arithmetic.",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    )
    assert tool.status_code == 201
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/tools/{tool.json()['id']}"
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
        ).status_code
        == 200
    )
    root = f"/v1/projects/{project_id}/workflows"
    workflow = client.post(root, json={"name": "RAG and calculator"}).json()
    draft = client.post(f"{root}/{workflow['id']}/versions").json()
    graph = {
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "rag", "type": "rag", "config": {"query": "${input}"}},
            {
                "id": "tool",
                "type": "tool",
                "config": {"tool_name": "calculate", "arguments": {"expression": "27 * 13"}},
            },
            {"id": "condition", "type": "condition", "config": {"variable": "tool", "equals": 351}},
            {"id": "llm", "type": "llm", "config": {"prompt": "Use ${rag} and ${tool}"}},
            {"id": "fallback", "type": "transform", "config": {"template": "Calculation failed"}},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "s-r", "source": "start", "target": "rag"},
            {"id": "r-t", "source": "rag", "target": "tool"},
            {"id": "t-c", "source": "tool", "target": "condition"},
            {"id": "c-l", "source": "condition", "target": "llm", "branch": "true"},
            {"id": "c-f", "source": "condition", "target": "fallback", "branch": "false"},
            {"id": "l-e", "source": "llm", "target": "end"},
            {"id": "f-e", "source": "fallback", "target": "end"},
        ],
    }
    assert (
        client.put(f"{root}/{workflow['id']}/versions/{draft['id']}", json=graph).status_code == 200
    )
    assert client.post(f"{root}/{workflow['id']}/versions/{draft['id']}/publish").status_code == 200
    unbound_agent, _unbound_version = _published_agent(client, project_id)
    unbound_session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": unbound_agent, "workflow_version_id": draft["id"]},
    )
    assert unbound_session.status_code == 409
    assert unbound_session.json()["code"] == "workflow_tool_unavailable"
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={"agent_id": agent_id, "workflow_version_id": draft["id"]},
    )
    assert session.status_code == 201
    session_id = session.json()["id"]
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session_id}/messages",
        json={"content": "What is the internal project identifier?"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["content"] == "ORCHID-FJORD-482 and 351"
    assert "ORCHID-FJORD-482" in llm.requests[0].messages[-1].content
    assert "351" in llm.requests[0].messages[-1].content
    runs = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/workflow-runs")
    run = runs.json()["items"][0]
    assert run["status"] == "completed"
    assert run["outputs"]["tool"] == 351
    assert "ORCHID-FJORD-482" in run["outputs"]["rag"]
    history = client.get(f"/v1/projects/{project_id}/sessions/{session_id}/messages")
    metadata = history.json()["items"][1]["parts"][0]["metadata"]
    assert metadata["tool_exchanges"][0]["name"] == "calculate"


def test_interrupted_workflow_rejects_different_text_without_losing_checkpoint(
    client: TestClient,
    project_id: str,
    test_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "xymphony_api.text_turn.create_llm_provider",
        lambda *_args, **_kwargs: FakeLLMProvider(chunks=["unused"]),
    )
    agent_id, version_id = _published_agent(client, project_id)
    root = f"/v1/projects/{project_id}/workflows"
    workflow = client.post(root, json={"name": "Interrupted text workflow"}).json()
    draft = client.post(f"{root}/{workflow['id']}/versions").json()
    assert (
        client.put(f"{root}/{workflow['id']}/versions/{draft['id']}", json=_graph()).status_code
        == 200
    )
    assert client.post(f"{root}/{workflow['id']}/versions/{draft['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent_id,
            "agent_version_id": version_id,
            "workflow_version_id": draft["id"],
        },
    ).json()
    factory = sessionmaker(bind=test_engine)
    run_id = uuid4()
    with factory.begin() as sql:
        sql.add(
            WorkflowRunRow(
                id=run_id,
                organization_id=UUID(session["organization_id"]),
                project_id=UUID(project_id),
                session_id=UUID(session["id"]),
                workflow_version_id=UUID(draft["id"]),
                status="paused",
                current_node_id="llm",
                completed_node_ids=["start"],
                outputs={},
                variables={"input": "original input", "last": "original input"},
            )
        )
    path = f"/v1/projects/{project_id}/sessions/{session['id']}"
    response = client.post(f"{path}/messages", json={"content": "different input"})
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "workflow_resume_input_mismatch"
    assert client.get(f"{path}/messages").json()["items"] == []
    with factory() as sql:
        run = sql.get(WorkflowRunRow, run_id)
        assert run is not None
        assert run.status == "paused"
        assert run.current_node_id == "llm"
        assert run.variables["input"] == "original input"


def test_workflow_checkpoint_preserves_grounding_references(client, project_id, test_engine):
    from datetime import UTC, datetime

    from xymphony_api.workflow_store import PostgresWorkflowRunStore
    from xymphony_contracts.grounding import GroundingSource
    from xymphony_contracts.workflow import WorkflowRun, WorkflowRunStatus

    agent_id, version_id = _published_agent(client, project_id)
    root = f"/v1/projects/{project_id}/workflows"
    workflow = client.post(root, json={"name": "Checkpoint provenance"}).json()
    draft = client.post(f"{root}/{workflow['id']}/versions").json()
    session = client.post(
        f"/v1/projects/{project_id}/sessions",
        json={
            "agent_id": agent_id,
            "agent_version_id": version_id,
        },
    ).json()
    source = GroundingSource(
        chunk_id=uuid4(),
        document_id=uuid4(),
        generation_id=uuid4(),
        content_sha256="a" * 64,
        start=0,
        end=10,
    )
    run = WorkflowRun(
        id=uuid4(),
        organization_id=UUID(session["organization_id"]),
        project_id=UUID(project_id),
        session_id=UUID(session["id"]),
        workflow_version_id=UUID(draft["id"]),
        status=WorkflowRunStatus.PAUSED,
        grounding_sources=(source,),
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    store = PostgresWorkflowRunStore(
        sessionmaker(bind=test_engine),
        organization_id=run.organization_id,
        project_id=run.project_id,
    )
    store.save(run)
    restored = store.active_run(run.session_id, run.workflow_version_id)
    assert restored is not None and restored.grounding_sources == (source,)
