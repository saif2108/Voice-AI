"""Public action plans, never private model reasoning."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from xymphony_contracts.workflow import WorkflowGraph, WorkflowNodeType, validate_workflow_graph


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    summary: str = Field(min_length=1, max_length=500)
    graph: WorkflowGraph


def validate_plan(plan: Plan, *, allowed_tools: set[str], max_steps: int) -> tuple[str, ...]:
    errors = list(validate_workflow_graph(plan.graph))
    steps = [
        n for n in plan.graph.nodes if n.type not in {WorkflowNodeType.START, WorkflowNodeType.END}
    ]
    if not steps or len(steps) > max_steps:
        errors.append("plan must contain between one and the configured maximum action steps")
    if len(plan.graph.nodes) > max_steps + 2:
        errors.append("plan has excess control nodes")
    nodes = {node.id: node for node in plan.graph.nodes}
    predecessors: dict[str, set[str]] = {node.id: set() for node in plan.graph.nodes}
    for edge in plan.graph.edges:
        if edge.source in nodes and edge.target in nodes:
            predecessors[edge.target].add(edge.source)
    if errors:
        return tuple(dict.fromkeys(errors))
    start = next(node.id for node in plan.graph.nodes if node.type == WorkflowNodeType.START)
    dominators = {key: ({key} if key == start else set(nodes)) for key in nodes}
    for _ in range(len(nodes)):
        for key in nodes:
            if key != start:
                parents = predecessors[key]
                common = (
                    set.intersection(*(dominators[parent] for parent in parents))
                    if parents
                    else set()
                )
                dominators[key] = {key} | common
    # A template can only read input, last, or an ancestor's result. Cycles are
    # rejected above; this bounded traversal cannot recurse on malicious graphs.
    for node in plan.graph.nodes:
        ancestors = dominators[node.id] - {node.id}
        if node.type == WorkflowNodeType.TOOL and node.config.get("tool_name") not in allowed_tools:
            errors.append(f"step {node.id} references an unavailable tool")
        values = str(node.config)
        referenced = set(re.findall(r"\$\{([a-zA-Z0-9_-]+)\}", values))
        retrieved_ancestors = {key for key in ancestors if nodes[key].type == WorkflowNodeType.RAG}
        if node.type == WorkflowNodeType.LLM and retrieved_ancestors - referenced:
            errors.append(f"step {node.id} must explicitly consume preceding retrieval results")
        for key in re.findall(r"\$\{([a-zA-Z0-9_-]+)\}", values):
            if key not in {"input", "last"} | ancestors:
                errors.append(f"step {node.id} references an unavailable result")
        if (
            node.type == WorkflowNodeType.CONDITION
            and node.config.get("variable") not in {"input", "last"} | ancestors
        ):
            errors.append(f"condition {node.id} references an unavailable result")
    return tuple(dict.fromkeys(errors))
