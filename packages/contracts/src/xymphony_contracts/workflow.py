"""Versioned workflow graph contracts and deterministic graph validation."""

from __future__ import annotations

from enum import StrEnum
from json import dumps
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, field_validator

from xymphony_contracts.grounding import GroundingSource


class WorkflowVersionStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"


class WorkflowNodeType(StrEnum):
    START = "start"
    END = "end"
    LLM = "llm"
    TOOL = "tool"
    RAG = "rag"
    CONDITION = "condition"
    TRANSFORM = "transform"


class WorkflowRunStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkflowNode(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=128)
    type: WorkflowNodeType
    config: dict[str, JsonValue] = Field(default_factory=dict)
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class WorkflowEdge(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=128)
    source: str
    target: str
    branch: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class WorkflowGraph(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nodes: tuple[WorkflowNode, ...] = Field(default=(), max_length=200)
    edges: tuple[WorkflowEdge, ...] = Field(default=(), max_length=400)

    @field_validator("nodes", "edges")
    @classmethod
    def bounded_configuration(
        cls, values: tuple[WorkflowNode, ...] | tuple[WorkflowEdge, ...]
    ) -> tuple[WorkflowNode, ...] | tuple[WorkflowEdge, ...]:
        serialized = [value.model_dump(mode="json") for value in values]
        if len(dumps(serialized, ensure_ascii=False).encode()) > 262144:
            raise ValueError("workflow configuration exceeds 256 KiB")

        def depth(value: JsonValue, level: int = 0) -> None:
            if level > 16:
                raise ValueError("workflow configuration exceeds maximum nesting depth")
            if isinstance(value, dict):
                for child in value.values():
                    depth(child, level + 1)
            elif isinstance(value, list):
                for child in value:
                    depth(child, level + 1)

        for value in serialized:
            depth(value)
        return values


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    organization_id: UUID
    project_id: UUID
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class WorkflowVersion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    workflow_id: UUID
    organization_id: UUID
    project_id: UUID
    version_n: int = Field(ge=1)
    status: WorkflowVersionStatus
    graph: WorkflowGraph
    created_at: AwareDatetime
    published_at: AwareDatetime | None = None


class WorkflowRun(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    grounding_sources: tuple[GroundingSource, ...] = Field(default=(), max_length=100)

    id: UUID
    organization_id: UUID
    project_id: UUID
    session_id: UUID
    workflow_version_id: UUID
    status: WorkflowRunStatus
    current_node_id: str | None = None
    completed_node_ids: tuple[str, ...] = ()
    outputs: dict[str, JsonValue] = Field(default_factory=dict)
    variables: dict[str, JsonValue] = Field(default_factory=dict)
    error_code: str | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    ended_at: AwareDatetime | None = None


def validate_workflow_graph(graph: WorkflowGraph) -> tuple[str, ...]:
    """Return all structural/configuration errors; executable graphs are acyclic."""
    errors: list[str] = []
    nodes = {node.id: node for node in graph.nodes}
    if len(nodes) != len(graph.nodes):
        errors.append("node IDs must be unique")
    edge_ids = {edge.id for edge in graph.edges}
    if len(edge_ids) != len(graph.edges):
        errors.append("edge IDs must be unique")
    starts = [node for node in graph.nodes if node.type == WorkflowNodeType.START]
    ends = [node for node in graph.nodes if node.type == WorkflowNodeType.END]
    if len(starts) != 1:
        errors.append("exactly one start node is required")
    if not ends:
        errors.append("at least one end node is required")

    outgoing: dict[str, list[WorkflowEdge]] = {node.id: [] for node in graph.nodes}
    incoming: dict[str, list[WorkflowEdge]] = {node.id: [] for node in graph.nodes}
    for edge in graph.edges:
        if edge.source not in nodes or edge.target not in nodes:
            errors.append(f"edge {edge.id} references a missing node")
            continue
        outgoing[edge.source].append(edge)
        incoming[edge.target].append(edge)
        if edge.source == edge.target:
            errors.append(f"node {edge.source} cannot connect to itself")

    for node in graph.nodes:
        links = outgoing[node.id]
        if node.type == WorkflowNodeType.START and incoming[node.id]:
            errors.append("start node cannot have incoming edges")
        if node.type == WorkflowNodeType.END:
            if links:
                errors.append(f"end node {node.id} cannot have outgoing edges")
            if node.config and (
                set(node.config) != {"value"} or not isinstance(node.config.get("value"), str)
            ):
                errors.append(f"end node {node.id} has unsupported configuration")
            continue
        if node.type == WorkflowNodeType.CONDITION:
            if {edge.branch for edge in links} != {"true", "false"} or len(links) != 2:
                errors.append(f"condition node {node.id} needs true and false edges")
            if set(node.config) != {"variable", "equals"} or not isinstance(
                node.config.get("variable"), str
            ):
                errors.append(f"condition node {node.id} needs variable and equals")
        elif len(links) != 1 or links[0].branch is not None:
            errors.append(f"node {node.id} needs one unlabelled outgoing edge")
        if node.type == WorkflowNodeType.LLM:
            if set(node.config) - {"prompt"} or not isinstance(node.config.get("prompt"), str):
                errors.append(f"llm node {node.id} needs a prompt template")
        elif node.type == WorkflowNodeType.RAG:
            if set(node.config) - {"query", "limit"} or not isinstance(
                node.config.get("query"), str
            ):
                errors.append(f"rag node {node.id} needs a query template")
            limit = node.config.get("limit", 5)
            if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
                errors.append(f"rag node {node.id} has an invalid limit")
        elif node.type == WorkflowNodeType.TOOL:
            if (
                set(node.config) - {"tool_name", "arguments"}
                or not isinstance(node.config.get("tool_name"), str)
                or not isinstance(node.config.get("arguments"), dict)
            ):
                errors.append(f"tool node {node.id} needs tool_name and arguments")
        elif node.type == WorkflowNodeType.TRANSFORM:
            if set(node.config) != {"template"} or not isinstance(node.config.get("template"), str):
                errors.append(f"transform node {node.id} needs a template")
        elif node.type == WorkflowNodeType.START and node.config:
            errors.append("start node cannot have configuration")

    if len(starts) == 1:
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in visiting:
                errors.append(f"cycle detected at node {node_id}")
                return
            if node_id in visited:
                return
            visiting.add(node_id)
            for edge in outgoing[node_id]:
                visit(edge.target)
            visiting.remove(node_id)
            visited.add(node_id)

        visit(starts[0].id)
        for node_id in nodes.keys() - visited:
            errors.append(f"node {node_id} is unreachable")
        for node_id in visited:
            if nodes[node_id].type != WorkflowNodeType.END and not outgoing[node_id]:
                errors.append(f"node {node_id} has no terminal path")
        if not any(end.id in visited for end in ends):
            errors.append("no end node is reachable")
    return tuple(dict.fromkeys(errors))
