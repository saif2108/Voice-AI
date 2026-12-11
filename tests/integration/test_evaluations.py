from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import BINDING
from tests.integration.job_helpers import drain_jobs
from tests.integration.test_deployments import _version
from xymphony_contracts.llm import LLMToolCall
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse


def _dataset(client: TestClient, project_id: str) -> str:
    response = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets",
        json={
            "name": "Smoke set",
            "description": "Deterministic local evaluation",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_pinned_evaluation_uses_runtime_and_links_trace(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLMProvider(chunks=["Orchid answer"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: fake)
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents",
        json={
            "name": "Evaluated",
        },
    ).json()["id"]
    version_id = _version(client, project_id, agent_id)
    dataset_id = _dataset(client, project_id)
    case_url = f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/cases"
    assert (
        client.post(
            case_url,
            json={
                "input_text": "What is the answer?",
                "grader": "exact",
                "expected": {"text": "Orchid answer"},
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            case_url,
            json={
                "input_text": "What is the answer again?",
                "grader": "facts",
                "expected": {"facts": ["Orchid", "missing"]},
            },
        ).status_code
        == 201
    )
    response = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/runs",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    drain_jobs()
    run = client.get(f"/v1/projects/{project_id}/evaluations/runs/{response.json()['id']}").json()
    assert run["agent_version_id"] == version_id
    assert run["status"] == "completed"
    assert (run["passed"], run["failed"], run["errors"]) == (1, 1, 0)
    results = client.get(f"/v1/projects/{project_id}/evaluations/runs/{run['id']}/results").json()[
        "items"
    ]
    assert len(results) == 2
    assert all(result["trace_id"] and result["session_id"] for result in results)
    trace_id = results[0]["trace_id"]
    operations = client.get(
        f"/v1/projects/{project_id}/execution/operations", params={"trace_id": trace_id}
    )
    assert operations.status_code == 200
    assert operations.json()["items"]
    assert len(fake.requests) == 2
    assert client.get(f"/v1/projects/{uuid4()}/evaluations/runs/{run['id']}").status_code == 404


def test_evaluation_rejects_unsafe_bound_tool(
    client: TestClient,
    project_id: str,
) -> None:
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents",
        json={
            "name": "Unsafe for evaluation",
        },
    ).json()["id"]
    created = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Use tools.",
            **BINDING,
            "tools": [{"tool_name": "customer_lookup", "enabled": True}],
        },
    )
    assert created.status_code == 201
    version_id = created.json()["id"]
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{version_id}/publish"
        ).status_code
        == 200
    )
    dataset_id = _dataset(client, project_id)
    client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/cases",
        json={
            "input_text": "Look up a customer",
            "grader": "policy",
            "expected": {"forbidden": ["secret"]},
        },
    )
    blocked = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/runs",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "unsafe_evaluation_tools"


def test_evaluation_grades_real_runtime_tool_call(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                chunks=[],
                tool_calls=(
                    LLMToolCall(
                        id="eval-calc", name="calculate", arguments='{"expression":"27*13"}'
                    ),
                ),
            ),
            FakeLLMResponse(chunks=["The answer is 351."]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: fake)
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents",
        json={
            "name": "Calculation eval",
        },
    ).json()["id"]
    draft = client.post(
        f"/v1/projects/{project_id}/agents/{agent_id}/versions",
        json={
            "instructions": "Use calculator.",
            **BINDING,
        },
    ).json()
    tool = client.post(
        f"/v1/projects/{project_id}/tools",
        json={
            "name": "calculate",
            "description": "Safe arithmetic",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
                "additionalProperties": False,
            },
        },
    ).json()
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{draft['id']}/tools/{tool['id']}"
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/v1/projects/{project_id}/agents/{agent_id}/versions/{draft['id']}/publish"
        ).status_code
        == 200
    )
    dataset_id = _dataset(client, project_id)
    assert (
        client.post(
            f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/cases",
            json={
                "input_text": "What is 27 times 13?",
                "grader": "tool_call",
                "expected": {"name": "calculate", "arguments": {"expression": "27*13"}},
            },
        ).status_code
        == 201
    )
    run = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/runs",
        json={"agent_id": agent_id, "agent_version_id": draft["id"]},
    )
    assert run.status_code == 202
    drain_jobs()
    completed = client.get(f"/v1/projects/{project_id}/evaluations/runs/{run.json()['id']}").json()
    assert completed["passed"] == 1
    assert len(fake.requests) == 2


def test_evaluation_case_failure_does_not_discard_other_results(
    client: TestClient,
    project_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLMProvider(chunks=["Good"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_k: fake)
    from xymphony_api import evaluation_jobs as evaluation

    original = evaluation.run_text_turn

    async def sometimes_fail(*args: object, **kwargs: object) -> str:
        if kwargs.get("content") == "fail this case":
            raise RuntimeError("simulated provider failure")
        return await original(*args, **kwargs)

    monkeypatch.setattr(evaluation, "run_text_turn", sometimes_fail)
    agent_id = client.post(
        f"/v1/projects/{project_id}/agents",
        json={
            "name": "Partial eval",
        },
    ).json()["id"]
    version_id = _version(client, project_id, agent_id)
    dataset_id = _dataset(client, project_id)
    url = f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/cases"
    for prompt in ("good case", "fail this case"):
        assert (
            client.post(
                url,
                json={
                    "input_text": prompt,
                    "grader": "exact",
                    "expected": {"text": "Good"},
                },
            ).status_code
            == 201
        )
    run = client.post(
        f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/runs",
        json={"agent_id": agent_id, "agent_version_id": version_id},
    )
    assert run.status_code == 202
    drain_jobs()
    completed = client.get(f"/v1/projects/{project_id}/evaluations/runs/{run.json()['id']}").json()
    assert completed["status"] == "failed"
    assert (completed["passed"], completed["errors"]) == (1, 1)
    results = client.get(
        f"/v1/projects/{project_id}/evaluations/runs/{run.json()['id']}/results"
    ).json()["items"]
    assert len(results) == 2
    assert any(result["error_code"] == "RuntimeError" for result in results)


def test_evaluation_project_scope_and_viewer_rbac(client: TestClient, project_id: str) -> None:
    dataset_id = _dataset(client, project_id)
    assert (
        client.get(f"/v1/projects/{uuid4()}/evaluations/datasets/{dataset_id}").status_code == 404
    )
    email = f"eval-viewer-{uuid4().hex[:8]}@test.invalid"
    registered = client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "a-long-test-password",
            "organization_name": "Evaluation viewer",
            "project_name": "Viewer project",
        },
    )
    assert registered.status_code == 201
    assert (
        client.post(
            f"/v1/projects/{project_id}/memberships",
            json={
                "email": email,
                "role": "viewer",
            },
        ).status_code
        == 201
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    assert (
        client.get(
            f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}", headers=headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/v1/projects/{project_id}/evaluations/datasets/{dataset_id}/cases",
            headers=headers,
            json={"input_text": "Blocked", "grader": "exact", "expected": {"text": "Blocked"}},
        ).status_code
        == 403
    )
