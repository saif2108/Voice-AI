from xymphony_contracts.workflow import (
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeType,
    validate_workflow_graph,
)


def node(node_id: str, kind: WorkflowNodeType, **config: object) -> WorkflowNode:
    return WorkflowNode(id=node_id, type=kind, config=config)


def edge(source: str, target: str, branch: str | None = None) -> WorkflowEdge:
    return WorkflowEdge(
        id=f"{source}-{target}-{branch}", source=source, target=target, branch=branch
    )


def test_valid_branching_graph() -> None:
    graph = WorkflowGraph(
        nodes=(
            node("start", WorkflowNodeType.START),
            node("check", WorkflowNodeType.CONDITION, variable="intent", equals="support"),
            node("answer", WorkflowNodeType.LLM, prompt="Answer ${input}"),
            node("fallback", WorkflowNodeType.TRANSFORM, template="Cannot help with ${input}"),
            node("end", WorkflowNodeType.END),
        ),
        edges=(
            edge("start", "check"),
            edge("check", "answer", "true"),
            edge("check", "fallback", "false"),
            edge("answer", "end"),
            edge("fallback", "end"),
        ),
    )
    assert validate_workflow_graph(graph) == ()


def test_rejects_missing_branch_and_unreachable_node() -> None:
    graph = WorkflowGraph(
        nodes=(
            node("start", WorkflowNodeType.START),
            node("check", WorkflowNodeType.CONDITION, variable="intent", equals="support"),
            node("orphan", WorkflowNodeType.RAG, query="${input}"),
            node("end", WorkflowNodeType.END),
        ),
        edges=(edge("start", "check"), edge("check", "end", "true")),
    )
    errors = validate_workflow_graph(graph)
    assert any("true and false" in error for error in errors)
    assert any("orphan is unreachable" in error for error in errors)


def test_rejects_cycle_and_invalid_node_configuration() -> None:
    graph = WorkflowGraph(
        nodes=(
            node("start", WorkflowNodeType.START),
            node("llm", WorkflowNodeType.LLM, ignored="configuration"),
            node("end", WorkflowNodeType.END),
        ),
        edges=(edge("start", "llm"), edge("llm", "start")),
    )
    errors = validate_workflow_graph(graph)
    assert any("cycle" in error for error in errors)
    assert any("llm node llm needs a prompt" in error for error in errors)
