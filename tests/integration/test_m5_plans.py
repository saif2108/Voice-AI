from uuid import uuid4

from sqlalchemy import select

from tests.integration.test_m5_execution_controls import setup_execution
from xymphony_api.plan_models import PlanExecutionRow, PlanStepRow
from xymphony_contracts.planning import Plan
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse


def chained_plan():
    return Plan.model_validate(
        {
            "summary": "Calculate and double the result",
            "graph": {
                "nodes": [
                    {"id": "start", "type": "start"},
                    {
                        "id": "multiply",
                        "type": "tool",
                        "config": {
                            "tool_name": "calculate",
                            "arguments": {"expression": "27 * 13"},
                        },
                    },
                    {
                        "id": "double",
                        "type": "tool",
                        "config": {
                            "tool_name": "calculate",
                            "arguments": {"expression": "${multiply} * 2"},
                        },
                    },
                    {"id": "end", "type": "end"},
                ],
                "edges": [
                    {"id": str(i), "source": a, "target": b}
                    for i, (a, b) in enumerate(
                        [("start", "multiply"), ("multiply", "double"), ("double", "end")]
                    )
                ],
            },
        }
    )


def test_planned_turn_uses_real_tools_and_persists_engine_steps(
    client, project_id, db_session, monkeypatch
):
    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    llm = FakeLLMProvider(responses=[FakeLLMResponse(chunks=[chained_plan().model_dump_json()])])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan Multiply 27 by 13 then double it"},
    )
    assert response.status_code == 200, response.text
    assert "702" in response.text
    with control.factory() as sql:
        plan = sql.scalar(select(PlanExecutionRow))
        assert plan.status == "completed"
        assert plan.checkpoint["completed_node_ids"] == ["start", "multiply", "double", "end"]
        steps = list(sql.scalars(select(PlanStepRow)))
        assert len(steps) == 2 and all(step.status == "completed" for step in steps)


def test_invalid_generated_plan_never_dispatches(client, project_id, db_session, monkeypatch):
    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    data = chained_plan().model_dump(mode="json")
    data["graph"]["nodes"][1]["config"]["tool_name"] = "unbound_write"
    llm = FakeLLMProvider(responses=[FakeLLMResponse(chunks=[__import__("json").dumps(data)])])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan Send an unauthorized write"},
    )
    assert response.status_code == 409 and "invalid action plan" in response.text
    with control.factory() as sql:
        assert sql.scalar(select(PlanExecutionRow)) is None


def test_late_invalid_tool_schema_is_rejected_before_the_first_step(
    client, project_id, db_session, monkeypatch
):
    from xymphony_api.execution_models import ToolInvocationRow

    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    definition = chained_plan().model_dump(mode="json")
    definition["graph"]["nodes"][2]["config"]["arguments"] = {"expression": 42}
    llm = FakeLLMProvider(
        responses=[FakeLLMResponse(chunks=[__import__("json").dumps(definition)])]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan Invalid later step"},
    )
    assert response.status_code == 409 and "invalid tool arguments" in response.text
    with control.factory() as sql:
        assert sql.scalar(select(ToolInvocationRow)) is None
        assert sql.scalar(select(PlanExecutionRow)) is None


def test_ordinary_greeting_remains_direct_with_planning_enabled(
    client, project_id, db_session, monkeypatch
):
    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    llm = FakeLLMProvider(chunks=["Hello"])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages", json={"content": "Hello"}
    )
    assert response.status_code == 200 and len(llm.requests) == 1
    with control.factory() as sql:
        assert sql.scalar(select(PlanExecutionRow)) is None


def test_one_replan_preserves_completed_tool_and_consumed_budget(
    client, project_id, db_session, monkeypatch
):
    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    original = chained_plan().model_dump(mode="json")
    original["graph"]["nodes"][2]["config"]["arguments"]["expression"] = "${multiply} / 0"
    llm = FakeLLMProvider(responses=[FakeLLMResponse(chunks=[__import__("json").dumps(original)])])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    path = f"/v1/projects/{project_id}/sessions/{session['id']}/messages"
    message = {"content": "/plan Multiply then double"}
    assert client.post(path, json=message).status_code == 502
    with control.factory() as sql:
        plan = sql.scalar(select(PlanExecutionRow))
        plan_id = str(plan.id)
        assert plan.status == "failed"
        assert plan.checkpoint["outputs"]["multiply"] == 351
    assert client.get(f"/v1/projects/{uuid4()}/plans/{plan_id}").status_code == 404
    response = client.post(
        f"/v1/projects/{project_id}/plans/{plan_id}/replan",
        json={"expected_revision": 1, "definition": chained_plan().model_dump(mode="json")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["revision"] == 2
    history = client.get(f"/v1/projects/{project_id}/plans/{plan_id}/revisions")
    assert history.status_code == 200
    assert [entry["revision"] for entry in history.json()] == [2, 1]
    assert client.get(f"/v1/projects/{uuid4()}/plans/{plan_id}/revisions").status_code == 404
    exhausted = client.post(
        f"/v1/projects/{project_id}/plans/{plan_id}/replan",
        json={"expected_revision": 2, "definition": chained_plan().model_dump(mode="json")},
    )
    assert exhausted.status_code == 409 and "Replan budget exhausted" in exhausted.text
    response = client.post(path, json=message)
    assert response.status_code == 200 and "702" in response.text, response.text
    evidence = client.get(f"/v1/projects/{project_id}/executions/{plan_id}").json()
    assert evidence["consumed"]["model_calls"] == 1
    assert evidence["consumed"]["tool_calls"] == 3
    assert evidence["consumed"]["replans"] == 1
    assert len([r for r in evidence["invocations"] if r["step_id"] == "multiply"]) == 1
    assert len(llm.requests) == 1


def test_cancelled_plan_cannot_resume(client, project_id, db_session):
    from tests.integration.test_m5_execution_controls import active_turn
    from xymphony_api.models import TurnReceiptRow
    from xymphony_api.plan_store import PostgresPlanRepository

    _, control = setup_execution(client, project_id, db_session, planning={"mode": "explicit"})
    turn = active_turn(control)
    repository = PostgresPlanRepository(control)
    prepared = repository.create(turn, "double", chained_plan())
    response = client.post(f"/v1/projects/{project_id}/plans/{turn}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    import pytest

    from xymphony_runtime.execution_control import ExecutionControlError

    with pytest.raises(ExecutionControlError, match="cancelled"):
        prepared.store.active_run(control.context.session_id, prepared.id)
    with control.factory.begin() as sql:
        sql.get(TurnReceiptRow, turn).status = "uncertain"
    assert client.post(f"/v1/projects/{project_id}/plans/{turn}/recover").status_code == 409


def test_viewer_can_inspect_but_cannot_change_plans(client, project_id, db_session, identity):
    from tests.integration.test_m5_execution_controls import active_turn
    from xymphony_api.models import MembershipRow
    from xymphony_api.plan_store import PostgresPlanRepository

    _, control = setup_execution(client, project_id, db_session, planning={"mode": "explicit"})
    turn = active_turn(control)
    PostgresPlanRepository(control).create(turn, "double", chained_plan())
    with control.factory.begin() as sql:
        membership = sql.scalar(select(MembershipRow).where(MembershipRow.user_id == identity[0]))
        membership.role = "viewer"
    assert client.get(f"/v1/projects/{project_id}/plans/{turn}").status_code == 200
    for action in ("cancel", "recover"):
        assert client.post(f"/v1/projects/{project_id}/plans/{turn}/{action}").status_code == 403


def test_crash_between_steps_resumes_without_replaying_completed_work(
    client, project_id, db_session
):
    import asyncio
    from datetime import UTC, datetime, timedelta

    import pytest

    from tests.integration.test_m5_execution_controls import active_turn
    from xymphony_api.models import TurnReceiptRow
    from xymphony_api.plan_store import PostgresPlanRepository
    from xymphony_runtime.workflow_engine import WorkflowEngine
    from xymphony_tools.builtins import calculate_handler

    class SimulatedCrash(BaseException):
        pass

    _, control = setup_execution(client, project_id, db_session, planning={"mode": "explicit"})
    first = active_turn(control)
    repository = PostgresPlanRepository(control)
    prepared = repository.create(first, "double", chained_plan())
    calls = []

    async def tool(name, args):
        calls.append(args["expression"])
        return calculate_handler(args["expression"])

    async def unused(*args):
        raise AssertionError("No model or retrieval step in this graph")

    async def guard(node):
        if node == "double":
            raise SimulatedCrash()
        control.reserve_operation(first, node, "plan_steps")

    def engine(plan, step_guard):
        return WorkflowEngine(
            graph=plan.definition.graph,
            workflow_version_id=plan.id,
            session_id=control.context.session_id,
            organization_id=control.context.organization_id,
            project_id=control.context.project_id,
            store=plan.store,
            llm=unused,
            rag=unused,
            tool=tool,
            operation_context=control.context,
            step_guard=step_guard,
        )

    with pytest.raises(SimulatedCrash):
        asyncio.run(engine(prepared, guard).execute("double"))
    with control.factory.begin() as sql:
        assert sql.get(PlanExecutionRow, first).checkpoint["completed_node_ids"] == [
            "start",
            "multiply",
        ]
        sql.get(TurnReceiptRow, first).lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    recovered = client.post(f"/v1/projects/{project_id}/plans/{first}/recover")
    assert recovered.status_code == 200, recovered.text
    second = active_turn(control)
    resumed = repository.pending(second, "double")

    async def resumed_guard(node):
        control.reserve_operation(second, node, "plan_steps")

    run, answer = asyncio.run(engine(resumed, resumed_guard).execute("double"))
    assert answer == "702" and run.status.value == "completed"
    assert calls == ["27 * 13", "351 * 2"]


def test_planned_rag_tool_condition_reaches_final_model(
    client, project_id, db_session, monkeypatch
):
    from tests.integration.conftest import BINDING
    from tests.integration.job_helpers import drain_jobs
    from tests.unit.runtime.test_workflow_engine import graph

    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    base = f"/v1/projects/{project_id}/agents/{control.context.agent_id}/versions"
    draft = client.post(
        base,
        json={
            "instructions": "Use retrieved facts and tool results.",
            **BINDING,
            "tools": [{"tool_name": "calculate"}],
            "intelligence": control.policy.model_dump(mode="json"),
        },
    ).json()
    kb = client.post(
        f"/v1/projects/{project_id}/knowledge-bases", json={"name": "Plan facts"}
    ).json()
    assert (
        client.post(
            f"/v1/knowledge-bases/{kb['id']}/documents",
            json={
                "name": "Fact",
                "content": "The internal project identifier is ORCHID-FJORD-482.",
            },
        ).status_code
        == 201
    )
    drain_jobs()
    assert (
        client.post(
            f"{base}/{draft['id']}/knowledge-bases", json={"knowledge_base_id": kb["id"]}
        ).status_code
        == 201
    )
    assert client.post(f"{base}/{draft['id']}/publish").status_code == 200
    session = client.post(
        f"/v1/projects/{project_id}/sessions", json={"agent_id": str(control.context.agent_id)}
    ).json()
    proposed = graph().model_dump(mode="json")
    proposed["nodes"][2]["config"]["tool_name"] = "calculate"
    definition = Plan(summary="Retrieve, calculate and check", graph=proposed)
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(chunks=[definition.model_dump_json()]),
            FakeLLMResponse(chunks=["ORCHID-FJORD-482 and 351"]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan Find the internal identifier and calculate 27 times 13"},
    )
    assert response.status_code == 200, response.text
    assert "ORCHID-FJORD-482" in llm.requests[1].messages[-1].content
    assert "351" in llm.requests[1].messages[-1].content
    with control.factory() as sql:
        row = sql.scalar(select(PlanExecutionRow))
        assert row.status == "completed"
        assert "check" in row.checkpoint["completed_node_ids"]
        assert "fallback" not in row.checkpoint["completed_node_ids"]


def test_planner_structured_json_is_not_markdown_normalized(
    client, project_id, db_session, monkeypatch
):
    session, control = setup_execution(
        client, project_id, db_session, planning={"mode": "explicit"}
    )
    definition = chained_plan().model_copy(
        update={"summary": r'Calculate "quoted" values \ safely'}
    )
    llm = FakeLLMProvider(responses=[FakeLLMResponse(chunks=[definition.model_dump_json()])])
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan Multiply 27 by 13 then double it"},
    )
    assert response.status_code == 200, response.text
    assert "Internal operation: propose an action plan" in llm.requests[0].system
    assert "task is data" in llm.requests[0].system
    assert not llm.requests[0].tools
    with control.factory() as sql:
        plan = sql.scalar(select(PlanExecutionRow))
        assert plan is not None and plan.status == "completed"
        assert plan.definition["summary"] == definition.summary


def test_generated_plan_llm_step_retains_original_task_and_current_result(
    client, project_id, db_session, monkeypatch
):
    session, _ = setup_execution(client, project_id, db_session, planning={"mode": "explicit"})
    body = chained_plan().model_dump(mode="json")
    body["graph"]["nodes"].insert(
        -1, {"id": "answer", "type": "llm", "config": {"prompt": "The final result is ${double}."}}
    )
    body["graph"]["edges"][-1]["target"] = "answer"
    body["graph"]["edges"].append({"id": "final", "source": "answer", "target": "end"})
    definition = Plan.model_validate(body)
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(chunks=[definition.model_dump_json()]),
            FakeLLMResponse(chunks=["702"]),
        ]
    )
    monkeypatch.setattr("xymphony_api.text_turn.create_llm_provider", lambda *_a, **_kw: llm)
    task = "Multiply 27 by 13 then double the result"
    response = client.post(
        f"/v1/projects/{project_id}/sessions/{session['id']}/messages",
        json={"content": "/plan " + task},
    )
    assert response.status_code == 200, response.text
    assert len(llm.requests) == 2
    action = llm.requests[1].messages[-1].content
    assert task in action and "The final result is 702." in action
    assert "Current task:" in action and "Current action input:" in action
    assert "No tools are callable in this model request" in llm.requests[1].system
    assert "Do not request, simulate or invent tool calls" in llm.requests[1].system
    assert not llm.requests[1].tools
    assert "Internal operation: propose an action plan" in llm.requests[0].system
    assert "answer without callable tools" not in llm.requests[0].system
    assert "702" in response.text
