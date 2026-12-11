from tests.unit.runtime.test_workflow_engine import graph
from xymphony_contracts.planning import Plan, validate_plan


def test_branch_result_cannot_be_read_after_join():
    data = graph().model_dump(mode="json")
    data["nodes"][2]["config"]["tool_name"] = "calculate"
    data["nodes"][-1]["config"] = {"value": "${llm}"}
    errors = validate_plan(
        Plan(summary="Unsafe join", graph=data), allowed_tools={"calculate"}, max_steps=8
    )
    assert "step end references an unavailable result" in errors


def test_cycle_is_rejected_before_dependency_traversal():
    data = graph().model_dump(mode="json")
    data["nodes"][2]["config"]["tool_name"] = "calculate"
    data["edges"][1]["target"] = "start"
    assert validate_plan(Plan(summary="Loop", graph=data), allowed_tools={"calculate"}, max_steps=8)


def test_plan_rejects_retrieval_not_consumed_by_model():
    data = graph().model_dump(mode="json")
    data["nodes"][2]["config"]["tool_name"] = "calculate"
    data["nodes"][4]["config"]["prompt"] = "Extract from ${input}"
    plan = Plan(summary="Extract a fact", graph=data)
    assert "step llm must explicitly consume preceding retrieval results" in validate_plan(
        plan, allowed_tools={"calculate"}, max_steps=8
    )
    data["nodes"][4]["config"]["prompt"] = "Extract from ${rag} using ${tool}"
    assert not validate_plan(
        Plan(summary="Extract a fact", graph=data), allowed_tools={"calculate"}, max_steps=8
    )
