from xymphony_api.evaluation import DeterministicGrader


def test_deterministic_text_fact_json_and_policy_graders() -> None:
    assert DeterministicGrader("exact").grade("A", {"text": "A"}, []).passed
    assert (
        DeterministicGrader("normalized")
        .grade("  Hello WORLD ", {"text": "hello world"}, [])
        .passed
    )
    facts = DeterministicGrader("facts").grade(
        "Orchid is in Riyadh", {"facts": ["Orchid", "Riyadh"]}, []
    )
    assert facts.passed and facts.score == 1
    structured = DeterministicGrader("json_fields").grade(
        '{"answer": 42}', {"fields": {"answer": 42}}, []
    )
    assert structured.passed
    assert (
        not DeterministicGrader("policy")
        .grade("secret leaked", {"forbidden": ["secret"]}, [])
        .passed
    )


def test_tool_name_and_arguments_are_checked() -> None:
    tools = [{"name": "calculate", "arguments": '{"expression":"27*13"}'}]
    assert (
        DeterministicGrader("tool_call")
        .grade("351", {"name": "calculate", "arguments": {"expression": "27*13"}}, tools)
        .passed
    )
    assert (
        not DeterministicGrader("tool_call")
        .grade("351", {"name": "calculate", "arguments": {"expression": "27*12"}}, tools)
        .passed
    )
