"""Checkpointed graph orchestration over existing LLM, RAG and tool capabilities."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from pydantic import JsonValue

from xymphony_contracts.grounding import GroundingSource
from xymphony_contracts.workflow import (
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowNodeType,
    WorkflowRun,
    WorkflowRunStatus,
    validate_workflow_graph,
)
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.observability import OperationRecorder, observe

logger = logging.getLogger(__name__)
_VARIABLE = re.compile(r"\$\{([a-zA-Z0-9_-]+)\}")


class WorkflowRunStore(Protocol):
    def active_run(self, session_id: UUID, workflow_version_id: UUID) -> WorkflowRun | None: ...

    def save(self, run: WorkflowRun) -> None: ...


class WorkflowExecutionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class WorkflowEngine:
    """Acyclic graph runner that saves a checkpoint before and after each node."""

    def __init__(
        self,
        *,
        graph: WorkflowGraph,
        workflow_version_id: UUID,
        session_id: UUID,
        organization_id: UUID,
        project_id: UUID,
        store: WorkflowRunStore,
        llm: Callable[[str], Awaitable[str]],
        rag: Callable[[str, int], Awaitable[str]],
        tool: Callable[[str, dict[str, JsonValue]], Awaitable[JsonValue]],
        operation_context: RuntimeContext | None = None,
        operation_recorder: OperationRecorder | None = None,
        step_guard: Callable[[str], Awaitable[None]] | None = None,
        checkpoint_loaded: Callable[[WorkflowRun], None] | None = None,
        grounding_sources: Callable[[], tuple[GroundingSource, ...]] | None = None,
    ) -> None:
        errors = validate_workflow_graph(graph)
        if errors:
            raise ValueError("Invalid workflow graph: " + "; ".join(errors))
        self._graph = graph
        self._version_id = workflow_version_id
        self._session_id = session_id
        self._organization_id = organization_id
        self._project_id = project_id
        self._store = store
        self._llm = llm
        self._rag = rag
        self._tool = tool
        self._operation_context = operation_context
        self._operation_recorder = operation_recorder
        self._step_guard = step_guard
        self._checkpoint_loaded = checkpoint_loaded
        self._grounding_sources = grounding_sources
        self._nodes = {node.id: node for node in graph.nodes}
        self._edges: dict[str, list[WorkflowEdge]] = {node.id: [] for node in graph.nodes}
        for edge in graph.edges:
            self._edges[edge.source].append(edge)

    async def execute(self, user_input: str) -> tuple[WorkflowRun, str]:
        run = self._store.active_run(self._session_id, self._version_id)
        if run is None:
            start = next(node for node in self._graph.nodes if node.type == WorkflowNodeType.START)
            now = datetime.now(UTC)
            run = WorkflowRun(
                id=uuid4(),
                organization_id=self._organization_id,
                project_id=self._project_id,
                session_id=self._session_id,
                workflow_version_id=self._version_id,
                status=WorkflowRunStatus.RUNNING,
                current_node_id=start.id,
                variables={"input": user_input, "last": user_input},
                created_at=now,
                updated_at=now,
            )
        else:
            if run.variables.get("input") != user_input:
                # A checkpoint belongs to its original turn. Do not resume it
                # under a different utterance and misattribute the answer.
                self._store.save(
                    run.model_copy(
                        update={
                            "status": WorkflowRunStatus.PAUSED,
                            "updated_at": datetime.now(UTC),
                        }
                    )
                )
                raise WorkflowExecutionError(
                    "workflow_resume_input_mismatch",
                    "Retry the interrupted input before sending a new message",
                )
            run = run.model_copy(
                update={
                    "status": WorkflowRunStatus.RUNNING,
                    "variables": {**run.variables, "input": user_input},
                    "updated_at": datetime.now(UTC),
                }
            )
        if self._checkpoint_loaded is not None:
            self._checkpoint_loaded(run)
        self._store.save(run)
        previous_run_id = None
        if self._operation_context is not None:
            previous_run_id = self._operation_context.workflow_run_id
            self._operation_context.workflow_run_id = run.id
        logger.info(
            "workflow_started",
            extra={"session_id": str(self._session_id), "workflow_run_id": str(run.id)},
        )
        try:
            while run.current_node_id is not None:
                node = self._nodes[run.current_node_id]
                logger.info(
                    "workflow_node_started",
                    extra={"workflow_run_id": str(run.id), "node_id": node.id},
                )
                output = await self._execute_node_traced(node, run.variables)
                variables = dict(run.variables)
                outputs = dict(run.outputs)
                if output is not None:
                    variables[node.id] = output
                    variables["last"] = output
                    outputs[node.id] = output
                next_id = self._next_node(node, variables)
                now = datetime.now(UTC)
                run = run.model_copy(
                    update={
                        "current_node_id": next_id,
                        "completed_node_ids": (*run.completed_node_ids, node.id),
                        "outputs": outputs,
                        "grounding_sources": self._grounding_sources()
                        if self._grounding_sources
                        else run.grounding_sources,
                        "variables": variables,
                        "updated_at": now,
                        "status": (
                            WorkflowRunStatus.COMPLETED
                            if next_id is None
                            else WorkflowRunStatus.RUNNING
                        ),
                        "ended_at": now if next_id is None else None,
                    }
                )
                self._store.save(run)
                logger.info(
                    "workflow_node_completed",
                    extra={"workflow_run_id": str(run.id), "node_id": node.id},
                )
            answer = str(run.variables.get("last", ""))
            logger.info("workflow_completed", extra={"workflow_run_id": str(run.id)})
            return run, answer
        except asyncio.CancelledError:
            current = self._nodes[run.current_node_id] if run.current_node_id else None
            now = datetime.now(UTC)
            interrupted_tool = current is not None and current.type == WorkflowNodeType.TOOL
            run = run.model_copy(
                update={
                    "status": (
                        WorkflowRunStatus.FAILED if interrupted_tool else WorkflowRunStatus.PAUSED
                    ),
                    "error_code": "tool_execution_interrupted" if interrupted_tool else None,
                    "updated_at": now,
                    "ended_at": now if interrupted_tool else None,
                }
            )
            self._store.save(run)
            logger.info(
                "workflow_failed" if interrupted_tool else "workflow_paused",
                extra={"workflow_run_id": str(run.id)},
            )
            raise
        except Exception as exc:
            if isinstance(exc, WorkflowExecutionError):
                code = exc.code
            else:
                code = "workflow_node_failed"
            run = run.model_copy(
                update={
                    "status": WorkflowRunStatus.FAILED,
                    "error_code": code,
                    "updated_at": datetime.now(UTC),
                    "ended_at": datetime.now(UTC),
                }
            )
            self._store.save(run)
            logger.exception(
                "workflow_node_failed",
                extra={"workflow_run_id": str(run.id), "node_id": run.current_node_id},
            )
            raise
        finally:
            if self._operation_context is not None:
                self._operation_context.workflow_run_id = previous_run_id

    async def _execute_node_traced(
        self, node: WorkflowNode, variables: dict[str, JsonValue]
    ) -> JsonValue | None:
        action = node.type not in {WorkflowNodeType.START, WorkflowNodeType.END}
        if self._step_guard is not None and action:
            await self._step_guard(node.id)
        starter = getattr(self._store, "start_node", None)
        if starter is not None and action:
            await asyncio.to_thread(starter, node.id)
        context = self._operation_context
        if context is None:
            return await self._execute_node(node, variables)
        previous_node_id = context.workflow_node_id
        context.workflow_node_id = node.id
        try:
            with observe(
                context,
                "workflow.node",
                recorder=self._operation_recorder,
                attributes={"node_type": node.type.value},
            ):
                return await self._execute_node(node, variables)
        finally:
            context.workflow_node_id = previous_node_id

    async def _execute_node(
        self, node: WorkflowNode, variables: dict[str, JsonValue]
    ) -> JsonValue | None:
        config = node.config
        match node.type:
            case WorkflowNodeType.START | WorkflowNodeType.CONDITION:
                return None
            case WorkflowNodeType.END:
                value = config.get("value")
                return _expand(value, variables) if isinstance(value, str) else None
            case WorkflowNodeType.TRANSFORM:
                return _expand(str(config["template"]), variables)
            case WorkflowNodeType.LLM:
                return await self._llm(_expand(str(config["prompt"]), variables))
            case WorkflowNodeType.RAG:
                limit = config.get("limit", 5)
                assert isinstance(limit, int)
                return await self._rag(_expand(str(config["query"]), variables), limit)
            case WorkflowNodeType.TOOL:
                args = config["arguments"]
                assert isinstance(args, dict)
                expanded = {
                    key: _expand(value, variables) if isinstance(value, str) else value
                    for key, value in args.items()
                }
                return await self._tool(str(config["tool_name"]), expanded)

    def _next_node(self, node: WorkflowNode, variables: dict[str, JsonValue]) -> str | None:
        if node.type == WorkflowNodeType.END:
            return None
        edges = self._edges[node.id]
        if node.type == WorkflowNodeType.CONDITION:
            variable = str(node.config["variable"])
            branch = "true" if variables.get(variable) == node.config["equals"] else "false"
            return str(next(edge.target for edge in edges if edge.branch == branch))
        return str(edges[0].target)


def _expand(template: str, variables: dict[str, JsonValue]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in variables:
            raise WorkflowExecutionError("missing_variable", f"Missing workflow variable: {key}")
        return str(variables[key])

    return _VARIABLE.sub(replace, template)
