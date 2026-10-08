import asyncio
from uuid import UUID, uuid4

import pytest
from pydantic import JsonValue

from xymphony_contracts.workflow import (
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    WorkflowRun,
    WorkflowRunStatus,
)
from xymphony_runtime.workflow_engine import WorkflowEngine, WorkflowExecutionError


class Store:
    def __init__(self) -> None:
        self.runs: dict[UUID, WorkflowRun] = {}
        self.checkpoints: list[WorkflowRun] = []

    def active_run(self, session_id: UUID, workflow_version_id: UUID) -> WorkflowRun | None:
        return next(
            (
                run
                for run in self.runs.values()
                if run.session_id == session_id
                and run.workflow_version_id == workflow_version_id
                and run.status == WorkflowRunStatus.PAUSED
            ),
            None,
        )

    def save(self, run: WorkflowRun) -> None:
        self.runs[run.id] = run
        self.checkpoints.append(run)


def graph() -> WorkflowGraph:
    return WorkflowGraph(
        nodes=(
            WorkflowNode(id="start", type="start"),
            WorkflowNode(id="rag", type="rag", config={"query": "${input}", "limit": 2}),
            WorkflowNode(
                id="tool",
                type="tool",
                config={"tool_name": "calculator", "arguments": {"expression": "27 * 13"}},
            ),
            WorkflowNode(id="check", type="condition", config={"variable": "tool", "equals": 351}),
            WorkflowNode(id="llm", type="llm", config={"prompt": "Use ${rag} and ${tool}"}),
            WorkflowNode(
                id="fallback", type="transform", config={"template": "Invalid calculation"}
            ),
            WorkflowNode(id="end", type="end"),
        ),
        edges=(
            WorkflowEdge(id="s-r", source="start", target="rag"),
            WorkflowEdge(id="r-t", source="rag", target="tool"),
            WorkflowEdge(id="t-c", source="tool", target="check"),
            WorkflowEdge(id="c-l", source="check", target="llm", branch="true"),
            WorkflowEdge(id="c-f", source="check", target="fallback", branch="false"),
            WorkflowEdge(id="l-e", source="llm", target="end"),
            WorkflowEdge(id="f-e", source="fallback", target="end"),
        ),
    )


def engine(
    store: Store, session_id: UUID, *, rag, tool, llm, checkpoint_loaded=None
) -> WorkflowEngine:
    return WorkflowEngine(
        graph=graph(),
        workflow_version_id=UUID(int=1),
        session_id=session_id,
        organization_id=UUID(int=2),
        project_id=UUID(int=3),
        store=store,
        llm=llm,
        rag=rag,
        tool=tool,
        checkpoint_loaded=checkpoint_loaded,
    )


@pytest.mark.asyncio
async def test_resume_supplies_committed_retrieval_checkpoint_before_model():
    store = Store()
    session_id = uuid4()
    seen = []

    async def rag(_query, _limit):
        return "Verified retrieved fact"

    async def tool(_name, _arguments):
        return 351

    async def llm(_prompt):
        return "answer"

    run, _ = await engine(store, session_id, rag=rag, tool=tool, llm=llm).execute("task")
    store.save(
        run.model_copy(
            update={
                "status": WorkflowRunStatus.PAUSED,
                "current_node_id": "llm",
                "completed_node_ids": ("start", "rag", "tool", "check"),
            }
        )
    )

    async def resumed_llm(prompt):
        assert seen[0].outputs["rag"] == "Verified retrieved fact"
        assert "Verified retrieved fact" in prompt
        return "answer"

    async def no_replay(*_args):
        raise AssertionError("Completed action was replayed")

    resumed, _ = await engine(
        store,
        session_id,
        rag=no_replay,
        tool=no_replay,
        llm=resumed_llm,
        checkpoint_loaded=seen.append,
    ).execute("task")
    assert resumed.status == WorkflowRunStatus.COMPLETED


@pytest.mark.asyncio
async def test_executes_real_callbacks_and_checkpoints_every_node() -> None:
    store = Store()
    calls: list[tuple[str, object]] = []

    async def rag(query: str, limit: int) -> str:
        calls.append(("rag", (query, limit)))
        return "The project is ORCHID-FJORD-482"

    async def tool(name: str, args: dict[str, JsonValue]) -> JsonValue:
        calls.append(("tool", (name, args)))
        return 351

    async def llm(prompt: str) -> str:
        calls.append(("llm", prompt))
        return "ORCHID-FJORD-482 and 351"

    run, answer = await engine(store, uuid4(), rag=rag, tool=tool, llm=llm).execute(
        "What is the project?"
    )
    assert answer == "ORCHID-FJORD-482 and 351"
    assert run.status == WorkflowRunStatus.COMPLETED
    assert run.completed_node_ids == ("start", "rag", "tool", "check", "llm", "end")
    assert calls[0] == ("rag", ("What is the project?", 2))
    assert calls[1][0] == "tool"
    assert calls[2] == ("llm", "Use The project is ORCHID-FJORD-482 and 351")
    assert len(store.checkpoints) == 7


@pytest.mark.asyncio
async def test_cancelled_rag_resumes_at_same_node_without_restarting() -> None:
    store = Store()
    session_id = uuid4()
    ready = asyncio.Event()

    async def blocked_rag(_query: str, _limit: int) -> str:
        ready.set()
        await asyncio.Event().wait()
        return "unreachable"

    async def tool(_name: str, _args: dict[str, JsonValue]) -> JsonValue:
        return 351

    async def llm(_prompt: str) -> str:
        return "done"

    first = engine(store, session_id, rag=blocked_rag, tool=tool, llm=llm)
    task = asyncio.create_task(first.execute("original input"))
    await ready.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    paused = store.active_run(session_id, UUID(int=1))
    assert paused is not None
    assert paused.current_node_id == "rag"
    assert paused.completed_node_ids == ("start",)

    async def working_rag(query: str, _limit: int) -> str:
        return query

    resumed = engine(store, session_id, rag=working_rag, tool=tool, llm=llm)
    with pytest.raises(WorkflowExecutionError) as mismatch:
        await resumed.execute("different input")
    assert mismatch.value.code == "workflow_resume_input_mismatch"
    assert store.active_run(session_id, UUID(int=1)).status == WorkflowRunStatus.PAUSED
    run, answer = await resumed.execute("original input")
    assert run.id == paused.id
    assert run.status == WorkflowRunStatus.COMPLETED
    assert run.completed_node_ids.count("start") == 1
    assert answer == "done"


@pytest.mark.asyncio
async def test_condition_false_branch_skips_llm() -> None:
    store = Store()

    async def rag(_query: str, _limit: int) -> str:
        return "retrieved"

    async def tool(_name: str, _args: dict[str, JsonValue]) -> JsonValue:
        return 0

    async def llm(_prompt: str) -> str:
        raise AssertionError("The false branch must not invoke the LLM")

    run, answer = await engine(store, uuid4(), rag=rag, tool=tool, llm=llm).execute("question")
    assert answer == "Invalid calculation"
    assert run.completed_node_ids == ("start", "rag", "tool", "check", "fallback", "end")


@pytest.mark.asyncio
async def test_interrupted_tool_is_failed_and_not_retried() -> None:
    store = Store()
    session_id = uuid4()
    entered = asyncio.Event()

    async def rag(_query: str, _limit: int) -> str:
        return "context"

    async def tool(_name: str, _args: dict[str, JsonValue]) -> JsonValue:
        entered.set()
        await asyncio.Event().wait()
        return 351

    async def llm(_prompt: str) -> str:
        return "answer"

    task = asyncio.create_task(
        engine(store, session_id, rag=rag, tool=tool, llm=llm).execute("question")
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    run = next(iter(store.runs.values()))
    assert run.status == WorkflowRunStatus.FAILED
    assert run.error_code == "tool_execution_interrupted"
    assert store.active_run(session_id, UUID(int=1)) is None
