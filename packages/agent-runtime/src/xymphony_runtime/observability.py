"""Optional execution spans and bounded product-level operation summaries.

No user content, tool arguments, or credentials are recorded here. A broken
telemetry backend must never change an agent turn's outcome.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from typing import Protocol
from uuid import UUID, uuid4

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from xymphony_runtime.context import RuntimeContext

logger = logging.getLogger(__name__)
_span_id: ContextVar[str | None] = ContextVar("xymphony_span_id", default=None)
_tracer = trace.get_tracer("xymphony.runtime")


def current_span_id() -> str:
    return _span_id.get() or uuid4().hex[:16]


@dataclass(frozen=True)
class OperationSummary:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    organization_id: UUID
    project_id: UUID
    session_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    deployment_id: UUID | None
    turn_id: UUID | None
    workflow_run_id: UUID | None
    workflow_node_id: str | None
    provider_call_id: str | None
    tool_call_id: str | None
    kind: str
    status: str
    started_at: datetime
    duration_ms: int
    process_id: UUID | None = None
    worker_id: UUID | None = None
    assignment_generation: int | None = None
    error_code: str | None = None
    attributes: Mapping[str, str | int | float | bool] = field(default_factory=dict)


class OperationRecorder(Protocol):
    def record(self, summary: OperationSummary) -> None: ...


@dataclass
class ObservationOutcome:
    """Allow a recovered operation failure to be reflected in its trace."""

    error_code: str | None = None
    attributes: dict[str, str | int | float | bool] = field(default_factory=dict)

    def fail(self, code: str) -> None:
        self.error_code = code


@contextmanager
def observe(
    context: RuntimeContext,
    kind: str,
    *,
    recorder: OperationRecorder | None = None,
    turn_id: UUID | None = None,
    attributes: Mapping[str, str | int | float | bool] | None = None,
) -> Iterator[ObservationOutcome]:
    """Nest spans across awaits and emit a bounded summary on exit."""
    started_at = datetime.now(UTC)
    started = perf_counter()
    parent = _span_id.get()
    span_id = uuid4().hex[:16]
    token = _span_id.set(span_id)
    status = "ok"
    error_code: str | None = None
    safe_attributes = dict(attributes or {})
    outcome = ObservationOutcome()
    scope = None
    span = None
    try:
        try:
            scope = _tracer.start_as_current_span(kind, record_exception=False)
            span = scope.__enter__()
            for key, value in safe_attributes.items():
                span.set_attribute(key, value)
            span.set_attribute("xymphony.trace_id", context.trace_id)
            span.set_attribute("xymphony.session_id", str(context.session_id))
        except Exception:
            logger.warning("otel_span_start_failed", exc_info=True)
            scope = None
            span = None
        try:
            yield outcome
        except BaseException as exc:
            status = "cancelled" if isinstance(exc, asyncio.CancelledError) else "error"
            error_code = getattr(exc, "code", type(exc).__name__)
            if span is not None:
                try:
                    # Exception strings/tracebacks can include prompts or provider bodies.
                    span.add_event("operation_failed", {"exception.type": type(exc).__name__})
                except Exception:
                    logger.warning("otel_record_exception_failed", exc_info=True)
            raise
    finally:
        safe_attributes.update(outcome.attributes)
        if outcome.error_code is not None and status != "error":
            status = "cancelled" if outcome.error_code == "cancelled" else "error"
            error_code = outcome.error_code
        if span is not None and status == "error":
            try:
                span.set_status(Status(StatusCode.ERROR, str(error_code or "operation failed")))
            except Exception:
                logger.warning("otel_span_status_failed", exc_info=True)
        if scope is not None:
            try:
                scope.__exit__(None, None, None)
            except Exception:
                logger.warning("otel_span_finish_failed", exc_info=True)
        _span_id.reset(token)
        if recorder is not None:
            summary = OperationSummary(
                trace_id=context.trace_id,
                span_id=span_id,
                parent_span_id=parent,
                organization_id=context.organization_id,
                project_id=context.project_id,
                session_id=context.session_id,
                agent_id=context.agent_id,
                agent_version_id=context.agent_version_id,
                deployment_id=context.deployment_id,
                turn_id=turn_id,
                workflow_run_id=context.workflow_run_id,
                workflow_node_id=context.workflow_node_id,
                provider_call_id=context.provider_call_id,
                tool_call_id=context.tool_call_id,
                process_id=context.process_id,
                worker_id=context.worker_id,
                assignment_generation=context.assignment_generation,
                kind=kind,
                status=status,
                started_at=started_at,
                duration_ms=max(0, round((perf_counter() - started) * 1000)),
                error_code=str(error_code)[:128] if error_code else None,
                attributes=safe_attributes,
            )
            try:
                recorder.record(summary)
            except Exception:
                logger.warning("operation_record_failed", exc_info=True)
