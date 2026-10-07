"""Project-scoped execution summaries. Runtime recording uses its own transaction."""

from __future__ import annotations

from sqlalchemy.orm import Session as SqlSession
from sqlalchemy.orm import sessionmaker

from xymphony_api.models import ExecutionOperationRow
from xymphony_runtime.observability import OperationSummary


class PostgresOperationRecorder:
    def __init__(self, session_factory: sessionmaker[SqlSession]) -> None:
        self._session_factory = session_factory

    def record(self, summary: OperationSummary) -> None:
        from xymphony_api.config import get_settings
        from xymphony_api.metrics_state import operation
        from xymphony_api.telemetry import enqueue

        operation(summary)
        enqueue(self, summary, get_settings().telemetry_queue_size)

    def persist(self, summary: OperationSummary) -> None:
        with self._session_factory.begin() as sql:
            sql.add(
                ExecutionOperationRow(
                    trace_id=summary.trace_id,
                    span_id=summary.span_id,
                    parent_span_id=summary.parent_span_id,
                    organization_id=summary.organization_id,
                    project_id=summary.project_id,
                    session_id=summary.session_id,
                    agent_id=summary.agent_id,
                    agent_version_id=summary.agent_version_id,
                    deployment_id=summary.deployment_id,
                    turn_id=summary.turn_id,
                    workflow_run_id=summary.workflow_run_id,
                    workflow_node_id=summary.workflow_node_id,
                    provider_call_id=summary.provider_call_id,
                    tool_call_id=summary.tool_call_id,
                    process_id=summary.process_id,
                    worker_id=summary.worker_id,
                    assignment_generation=summary.assignment_generation,
                    kind=summary.kind,
                    status=summary.status,
                    started_at=summary.started_at,
                    duration_ms=summary.duration_ms,
                    error_code=summary.error_code,
                    attributes=dict(summary.attributes),
                )
            )
