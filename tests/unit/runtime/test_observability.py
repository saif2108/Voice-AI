from uuid import uuid4

import pytest

from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.dispatch import llm_response_event
from xymphony_runtime.observability import OperationSummary, observe


def _context() -> RuntimeContext:
    return RuntimeContext(
        session_id=uuid4(), organization_id=uuid4(), project_id=uuid4(),
        agent_id=uuid4(), agent_version_id=uuid4(), config_hash="a" * 64,
    )


class Recorder:
    def __init__(self) -> None:
        self.items: list[OperationSummary] = []

    def record(self, summary: OperationSummary) -> None:
        self.items.append(summary)


def test_nested_operation_and_event_share_trace_identity() -> None:
    context = _context()
    turn_id = uuid4()
    recorder = Recorder()
    with observe(context, "agent.turn", recorder=recorder, turn_id=turn_id):
        with observe(context, "llm.call", recorder=recorder, turn_id=turn_id):
            event = llm_response_event(context, turn_id=turn_id, text="hello", finish_reason="stop")
    assert event.trace is not None
    assert event.trace.trace_id == context.trace_id
    assert event.trace.span_id == recorder.items[0].span_id
    assert recorder.items[0].parent_span_id == recorder.items[1].span_id
    assert all(item.turn_id == turn_id and item.duration_ms >= 0 for item in recorder.items)


def test_telemetry_recorder_failure_does_not_fail_turn() -> None:
    class BrokenRecorder:
        def record(self, summary: OperationSummary) -> None:
            raise RuntimeError("exporter unavailable")

    with observe(_context(), "agent.turn", recorder=BrokenRecorder()):
        pass


def test_observe_records_error_without_swallowing_exception() -> None:
    recorder = Recorder()
    with pytest.raises(ValueError, match="failed"):
        with observe(_context(), "tool.execute", recorder=recorder):
            raise ValueError("failed")
    assert recorder.items[0].status == "error"
    assert recorder.items[0].error_code == "ValueError"


def test_observe_records_recovered_failure() -> None:
    recorder = Recorder()
    with observe(_context(), "rag.retrieve", recorder=recorder) as outcome:
        outcome.fail("rag_retrieval_timeout")
    assert recorder.items[0].status == "error"
    assert recorder.items[0].error_code == "rag_retrieval_timeout"
