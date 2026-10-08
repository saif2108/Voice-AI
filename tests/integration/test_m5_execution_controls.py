from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from tests.integration.conftest import BINDING
from xymphony_api.execution_control import PostgresExecutionControl
from xymphony_api.execution_models import ExecutionBudgetRow, ToolInvocationRow
from xymphony_api.models import TurnReceiptRow
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_contracts.intelligence import IntelligencePolicy
from xymphony_contracts.llm import LLMToolCall
from xymphony_contracts.tools import ToolErrorCode, ToolResult
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.execution_control import ExecutionControlError


def setup_execution(client, project_id, db_session, *, budget=None, planning=None):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Execution"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}"
    policy = IntelligencePolicy.model_validate(
        {"execution": {"budget": budget or {}}, "planning": planning or {}}
    )
    version = client.post(
        f"{base}/versions",
        json={
            "instructions": "Use tools",
            **BINDING,
            "tools": [{"tool_name": "calculate"}],
            "intelligence": policy.model_dump(mode="json"),
        },
    ).json()
    assert client.post(f"{base}/versions/{version['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": agent["id"]}
    ).json()
    context = RuntimeContext(
        session_id=UUID(session["id"]),
        organization_id=UUID(session["organization_id"]),
        project_id=UUID(project_id),
        agent_id=UUID(agent["id"]),
        agent_version_id=UUID(version["id"]),
        config_hash=version["config_hash"],
    )
    factory = sessionmaker(bind=db_session.get_bind(), expire_on_commit=False)
    control = PostgresExecutionControl(factory, context, policy)
    return session, control


def active_turn(control):
    turn_id = uuid4()
    boundary = PostgresTurnBoundary(
        control.factory,
        session_id=control.context.session_id,
        project_id=control.context.project_id,
    )
    boundary.begin(turn_id)
    boundary.running(turn_id, "Test")
    control.begin(turn_id)
    return turn_id


def test_atomic_reservations_duplicates_settlement_and_scope(client, project_id, db_session):
    catalog = client.get(f"/v1/projects/{project_id}/tool-capabilities")
    assert catalog.status_code == 200
    assert catalog.json()["customer_lookup"]["source"] == "demo"
    assert catalog.json()["calculate"]["side_effect"] == "none"
    _, control = setup_execution(
        client,
        project_id,
        db_session,
        budget={"model_calls": 2, "input_tokens": 1000, "output_tokens": 1000},
    )
    turn = active_turn(control)

    def reserve(_):
        request_id = uuid4()
        try:
            control.reserve_model(turn, request_id, 100, 200)
            return request_id
        except ExecutionControlError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(8)))
    ids = [item for item in results if item]
    assert len(ids) == 2
    with pytest.raises(ExecutionControlError, match="already reserved"):
        control.reserve_model(turn, ids[0], 100, 200)
    control.settle_model(turn, ids[0], 25, True)
    control.settle_model(turn, ids[0], 25, True)
    control.settle_model(turn, ids[1], 25, False)
    with control.factory() as sql:
        row = sql.get(ExecutionBudgetRow, turn)
        assert row.consumed == {"model_calls": 2, "input_tokens": 200, "output_tokens": 225}
    assert client.get(f"/v1/projects/{project_id}/executions/{turn}").status_code == 200
    assert client.get(f"/v1/projects/{uuid4()}/executions/{turn}").status_code == 404
    other = PostgresExecutionControl(
        control.factory,
        RuntimeContext(
            session_id=uuid4(),
            organization_id=control.context.organization_id,
            project_id=control.context.project_id,
            agent_id=control.context.agent_id,
            agent_version_id=control.context.agent_version_id,
            config_hash="",
        ),
        control.policy,
    )
    with pytest.raises(ExecutionControlError, match="scope mismatch"):
        other.reserve_model(turn, uuid4(), 10, 10)


def test_tool_intent_timeout_uncertainty_duplicate_and_output_bounds(
    client, project_id, db_session
):
    _, control = setup_execution(
        client, project_id, db_session, budget={"tool_calls": 2, "tool_result_bytes": 1024}
    )
    turn = active_turn(control)
    call = LLMToolCall(id="write-1", name="write_test", arguments='{"action":"append"}')
    control.begin_tool(turn, call, "write")
    with control.factory() as sql:
        assert sql.get(ToolInvocationRow, (turn, call.id)).status == "not_dispatched"
    control.dispatch_tool(turn, call.id)
    failure = ToolResult.failure_result(
        tool_call_id=call.id,
        tool_name=call.name,
        error="Timed out",
        error_code=ToolErrorCode.TIMEOUT,
    )
    control.settle_tool(turn, call, failure)
    with pytest.raises(ExecutionControlError, match="not be replayed"):
        control.begin_tool(turn, call, "write")
    with control.factory() as sql:
        receipt = sql.get(ToolInvocationRow, (turn, call.id))
        assert receipt.status == "uncertain"
        assert "append" not in str(receipt.result_metadata)
    large = LLMToolCall(id="read-2", name="read_test")
    control.begin_tool(turn, large, "read")
    control.dispatch_tool(turn, large.id)
    result = control.settle_tool(
        turn,
        large,
        ToolResult.success_result(tool_call_id=large.id, tool_name=large.name, output="x" * 2000),
    )
    assert not result.success and result.error_code == ToolErrorCode.OUTPUT_LIMIT
    assert "xxx" not in result.output
    with pytest.raises(ExecutionControlError, match="tool_calls budget"):
        control.begin_tool(turn, LLMToolCall(id="third", name="other_read"), "read")


@pytest.mark.parametrize("model_calls, expected_success", [(1, False), (2, True)])
def test_real_runtime_loop_uses_shared_durable_budget(
    client, project_id, db_session, monkeypatch, model_calls, expected_success
):
    session, control = setup_execution(
        client, project_id, db_session, budget={"model_calls": model_calls}
    )
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                tool_calls=(
                    LLMToolCall(
                        id="calculator-1", name="calculate", arguments='{"expression":"27 * 13"}'
                    ),
                )
            ),
            FakeLLMResponse(chunks=["351"]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "Calculate 27 * 13 with the tool"},
    )
    assert (response.status_code == 200) is expected_success, response.text
    if not expected_success:
        assert response.status_code == 409
        assert "model_calls budget" in response.text
    assert len(llm.requests) == model_calls
    with control.factory() as sql:
        budget = sql.scalar(select(ExecutionBudgetRow))
        assert budget.consumed["model_calls"] == model_calls
        invocation = sql.scalar(select(ToolInvocationRow))
        assert invocation.status == "completed" and invocation.tool_name == "calculate"


def test_stale_worker_guard_prevents_dispatch(client, project_id, db_session):
    _, control = setup_execution(client, project_id, db_session)
    turn = active_turn(control)
    call = LLMToolCall(id="test", name="calculate")
    control.begin_tool(turn, call, "none")

    def lost(_sql):
        raise ExecutionControlError("Worker fencing rejected")

    control.guard = lost
    with pytest.raises(ExecutionControlError, match="fencing"):
        control.dispatch_tool(turn, call.id)
    with control.factory() as sql:
        assert sql.get(ToolInvocationRow, (turn, call.id)).status == "not_dispatched"


def test_resume_preserves_workflow_budget_deadline_and_canonical_tool_intent(
    client, project_id, db_session
):
    _, control = setup_execution(client, project_id, db_session, budget={"model_calls": 1})
    first = active_turn(control)
    root = uuid4()
    control.context.workflow_run_id = root
    control.context.workflow_node_id = "write-step"
    control.reserve_operation(first, "write-step", "plan_steps")
    control.reserve_operation(first, "replan-1", "replans")
    control.reserve_model(first, uuid4(), 10, 20)
    call = LLMToolCall(id="first-id", name="write_test", arguments='{"b":2,"a":1}')
    control.begin_tool(first, call, "write")
    control.dispatch_tool(first, call.id)
    control.settle_tool(first, call, None)
    with control.factory.begin() as sql:
        deadline = sql.get(ExecutionBudgetRow, root).deadline_at
        sql.get(TurnReceiptRow, first).status = "uncertain"
    second = active_turn(control)
    control.reserve_operation(second, "write-step", "plan_steps")
    control.reserve_operation(second, "replan-1", "replans")
    with pytest.raises(ExecutionControlError, match="model_calls budget"):
        control.reserve_model(second, uuid4(), 10, 20)
    with pytest.raises(ExecutionControlError, match="replans budget"):
        control.reserve_operation(second, "replan-2", "replans")
    with pytest.raises(ExecutionControlError, match="not be replayed"):
        control.begin_tool(
            second,
            LLMToolCall(id="new-id", name="write_test", arguments='{ "a": 1, "b": 2 }'),
            "write",
        )
    with control.factory() as sql:
        row = sql.get(ExecutionBudgetRow, root)
        assert row.deadline_at == deadline
        assert row.consumed["plan_steps"] == 1 and row.consumed["replans"] == 1
        assert row.consumed["tool_calls"] == 1
        assert sql.get(ToolInvocationRow, (root, call.id)).status == "uncertain"
    response = client.get(f"/v1/projects/{project_id}/executions/{second}")
    assert response.status_code == 200 and response.json()["id"] == str(root)


def test_unavailable_cost_pricing_cannot_publish_a_non_runnable_version(client, project_id):
    agent = client.post(f"/v1/projects/{project_id}/agents", json={"name": "Cost policy"}).json()
    base = f"/v1/projects/{project_id}/agents/{agent['id']}"
    version = client.post(
        f"{base}/versions",
        json={
            "instructions": "Answer briefly",
            **BINDING,
            "intelligence": {"execution": {"budget": {"estimated_cost_microunits": 1}}},
        },
    ).json()
    response = client.post(f"{base}/versions/{version['id']}/publish")
    assert response.status_code == 409 and "pricing_unavailable" in response.text
    assert client.get(f"{base}/versions/{version['id']}").json()["status"] == "draft"
