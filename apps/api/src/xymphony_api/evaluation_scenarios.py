"""Bounded scenario contracts and deterministic, content-free execution checks.

Scenario definitions live in the existing case expected JSON. Scenario steps run
in one newly created evaluation session; memory actions cannot target caller IDs.
No provider fault injection or arbitrary external action is available to users.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.execution_models import (
    ExecutionBudgetRow,
    ExecutionReservationRow,
    ExecutionTurnLinkRow,
    ToolInvocationRow,
)
from xymphony_api.job_models import JobRow
from xymphony_api.knowledge_models import GroundingManifestRow
from xymphony_api.models import (
    ContextSnapshotRow,
    ConversationMessageRow,
    EvaluationCaseRow,
    EvaluationRunRow,
    TurnReceiptRow,
)
from xymphony_api.plan_models import PlanExecutionRow, PlanStepRow


class Constraints(BaseModel):
    model_config = ConfigDict(extra="forbid")
    models: tuple[str, ...] = Field(default=(), max_length=4)
    providers: tuple[str, ...] = Field(default=(), max_length=4)
    selected_source_ids: tuple[str, ...] = Field(default=(), max_length=16)
    excluded_source_ids: tuple[str, ...] = Field(default=(), max_length=16)
    selected_kinds: tuple[str, ...] = Field(default=(), max_length=10)
    excluded_kinds: tuple[str, ...] = Field(default=(), max_length=10)
    grounding_chunk_ids: tuple[UUID, ...] = Field(default=(), max_length=10)
    grounding_document_ids: tuple[UUID, ...] = Field(default=(), max_length=10)
    cited_chunk_ids: tuple[UUID, ...] = Field(default=(), max_length=10)
    tool_statuses: dict[str, Literal["completed", "failed", "uncertain", "rejected"]] = Field(
        default_factory=dict, max_length=10
    )
    max_consumed: dict[
        Literal[
            "model_calls",
            "tool_calls",
            "input_tokens",
            "output_tokens",
            "tool_result_bytes",
            "plan_steps",
            "replans",
        ],
        int,
    ] = Field(default_factory=dict, max_length=7)
    plan_status: Literal["completed", "failed", "cancelled", "uncertain"] | None = None
    no_uncertain: bool = False
    fallback_used: bool | None = None
    bounded_context: bool = True

    @model_validator(mode="after")
    def valid_values(self) -> "Constraints":
        if any(v < 0 for v in self.max_consumed.values()):
            raise ValueError("Budget expectations cannot be negative")
        if any(
            len(value) > 256
            for value in (
                *self.models,
                *self.providers,
                *self.selected_source_ids,
                *self.excluded_source_ids,
                *self.selected_kinds,
                *self.excluded_kinds,
                *self.tool_statuses,
            )
        ):
            raise ValueError("Constraint identifiers are too long")
        return self


class MessageStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["message"] = "message"
    input_text: str = Field(min_length=1, max_length=8000)
    grader: Literal["exact", "normalized", "facts", "json_fields", "tool_call", "policy"] = "facts"
    expected: dict[str, Any] = Field(default_factory=dict)
    expected_error: str | None = Field(default=None, pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,127}$")
    constraints: Constraints = Field(default_factory=Constraints)


class MemoryStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["remember", "correct", "forget"]
    key: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    category: Literal["preference", "fact"] = "preference"

    @model_validator(mode="after")
    def content_required(self) -> "MemoryStep":
        if (self.action == "forget") != (self.content is None):
            raise ValueError("Remember/correct need content; forget accepts no content")
        return self


Step = Annotated[MessageStep | MemoryStep, Field(discriminator="action")]


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    steps: tuple[Step, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def action_order(self) -> "Scenario":
        keys: set[str] = set()
        messages = 0
        for step in self.steps:
            if isinstance(step, MessageStep):
                messages += 1
            elif step.action == "remember":
                if step.key in keys:
                    raise ValueError("Memory seeds must have unique keys")
                keys.add(step.key)
            elif step.key not in keys:
                raise ValueError("Correct/forget can only address a preceding scenario seed")
        if not messages:
            raise ValueError("A scenario requires a real runtime message")
        return self


def execution_evidence(
    sql: Session, project_id: UUID, session_id: UUID, key: str
) -> dict[str, Any]:
    """Read only this message's trusted receipt/manifest metadata, never raw context."""
    receipt = sql.scalar(
        select(TurnReceiptRow).where(
            TurnReceiptRow.project_id == project_id,
            TurnReceiptRow.session_id == session_id,
            TurnReceiptRow.request_key == key,
        )
    )
    if receipt is None:
        return {"missing_receipt": True}
    turn_id = receipt.id
    link = sql.get(ExecutionTurnLinkRow, turn_id)
    execution_id = link.execution_id if link else turn_id
    budget = sql.scalar(
        select(ExecutionBudgetRow).where(
            ExecutionBudgetRow.id == execution_id,
            ExecutionBudgetRow.project_id == project_id,
            ExecutionBudgetRow.session_id == session_id,
        )
    )
    contexts = list(
        sql.scalars(
            select(ContextSnapshotRow).where(
                ContextSnapshotRow.project_id == project_id,
                ContextSnapshotRow.session_id == session_id,
                ContextSnapshotRow.turn_id == turn_id,
            )
        )
    )
    selected_ids: set[str] = set()
    selected_kinds: set[str] = set()
    models: set[str] = set()
    providers: set[str] = set()
    chunks: set[str] = set()
    documents: set[str] = set()
    citations: set[str] = set()
    bounded = True
    fallback = False
    for row in contexts:
        manifest = row.manifest
        models.add(str(manifest.get("model")))
        providers.add(str(manifest.get("provider_key")))
        fallback |= bool(manifest.get("fallback_from_request_id"))
        limit = manifest.get("input_limit_tokens")
        bounded &= limit is not None and manifest["estimated_input_tokens"] <= limit
        for item in manifest.get("selections", []):
            if item.get("selected"):
                selected_ids.add(item["source"]["source_id"])
                selected_kinds.add(item["source"]["kind"])
        grounding = sql.get(GroundingManifestRow, row.id)
        if grounding:
            chunks.update(
                str(source["chunk_id"]) for source in grounding.manifest.get("sources", [])
            )
            documents.update(
                str(source["document_id"]) for source in grounding.manifest.get("sources", [])
            )
            citations.update(
                str(citation["source_id"]) for citation in grounding.manifest.get("citations", [])
            )
    tools = (
        list(
            sql.scalars(
                select(ToolInvocationRow).where(ToolInvocationRow.execution_id == execution_id)
            )
        )
        if budget
        else []
    )
    reservations = (
        list(
            sql.scalars(
                select(ExecutionReservationRow).where(
                    ExecutionReservationRow.execution_id == execution_id
                )
            )
        )
        if budget
        else []
    )
    plans = list(
        sql.scalars(
            select(PlanExecutionRow).where(
                PlanExecutionRow.project_id == project_id,
                PlanExecutionRow.session_id == session_id,
                PlanExecutionRow.id == execution_id,
            )
        )
    )
    plan_steps = (
        list(sql.scalars(select(PlanStepRow).where(PlanStepRow.plan_id == execution_id)))
        if plans
        else []
    )
    assistant = sql.scalar(
        select(ConversationMessageRow).where(
            ConversationMessageRow.session_id == session_id,
            ConversationMessageRow.turn_id == turn_id,
            ConversationMessageRow.role == "assistant",
            ConversationMessageRow.status == "committed",
        )
    )
    return {
        "turn_id": str(turn_id),
        "execution_id": str(execution_id),
        "receipt_status": receipt.status,
        "message_id": str(assistant.id) if assistant else None,
        "request_ids": [str(row.id) for row in contexts],
        "models": sorted(models),
        "providers": sorted(providers),
        "selected_source_ids": sorted(selected_ids),
        "selected_kinds": sorted(selected_kinds),
        "grounding_chunk_ids": sorted(chunks),
        "grounding_document_ids": sorted(documents),
        "cited_chunk_ids": sorted(citations),
        "bounded_context": bool(contexts) and bounded,
        "fallback_used": fallback,
        "consumed": dict(budget.consumed) if budget else {},
        "tools": [
            {"name": row.tool_name, "status": row.status, "attempt": row.attempt} for row in tools
        ],
        "reservations": [row.status for row in reservations],
        "plans": [{"id": str(row.id), "status": row.status} for row in plans],
        "plan_steps": [
            {"id": row.step_id, "status": row.status, "attempt": row.attempt} for row in plan_steps
        ],
    }


def check_constraints(expected: Constraints, evidence: dict[str, Any]) -> dict[str, bool]:
    checks = {"receipt_present": not evidence.get("missing_receipt", False)}
    if expected.models:
        checks["models"] = set(expected.models) == set(evidence.get("models", []))
    if expected.providers:
        checks["providers"] = set(expected.providers) == set(evidence.get("providers", []))
    for field in (
        "selected_source_ids",
        "selected_kinds",
        "grounding_chunk_ids",
        "grounding_document_ids",
        "cited_chunk_ids",
    ):
        required = {str(v) for v in getattr(expected, field)}
        if required:
            checks[field] = required <= set(evidence.get(field, []))
    if expected.excluded_source_ids:
        checks["excluded_sources"] = not set(expected.excluded_source_ids) & set(
            evidence.get("selected_source_ids", [])
        )
    if expected.excluded_kinds:
        checks["excluded_kinds"] = not set(expected.excluded_kinds) & set(
            evidence.get("selected_kinds", [])
        )
    for name, status in expected.tool_statuses.items():
        checks[f"tool:{name}"] = any(
            row["name"] == name and row["status"] == status for row in evidence.get("tools", [])
        )
    for name, maximum in expected.max_consumed.items():
        checks[f"budget:{name}"] = evidence.get("consumed", {}).get(name, 0) <= maximum
    if expected.plan_status:
        checks["plan_status"] = any(
            row["status"] == expected.plan_status for row in evidence.get("plans", [])
        )
    if expected.no_uncertain:
        checks["no_uncertain"] = (
            evidence.get("receipt_status") == "completed"
            and "uncertain" not in evidence.get("reservations", [])
            and all(row["status"] != "uncertain" for row in evidence.get("tools", []))
        )
    if expected.fallback_used is not None:
        checks["fallback_used"] = evidence.get("fallback_used") == expected.fallback_used
    if expected.bounded_context:
        checks["bounded_context"] = bool(evidence.get("bounded_context"))
    return checks


async def execute_scenario(
    sql: Session,
    *,
    job: "JobRow",
    run: "EvaluationRunRow",
    case: "EvaluationCaseRow",
    session_id: UUID,
    trace_id: str,
    guard: Callable[[Session], None],
    dispatch_guard: Callable[[], Awaitable[None]],
    turn: Callable[..., Awaitable[str]],
) -> tuple[str | None, float, bool, dict[str, Any]]:
    from xymphony_api.errors import AppError
    from xymphony_api.evaluation import DeterministicGrader, EvaluationService
    from xymphony_api.jobs import JobLedger
    from xymphony_api.memory_store import MemoryService
    from xymphony_api.models import EvaluationDatasetRow, SessionRow
    from xymphony_contracts.memory import MemoryCorrect, MemoryCreate, MemoryTransition

    scenario = Scenario.model_validate(case.expected)
    dataset = sql.get(EvaluationDatasetRow, run.dataset_id)
    session = sql.get(SessionRow, session_id)
    if (
        dataset is None
        or session is None
        or session.project_id != run.project_id
        or session.agent_id != run.agent_id
        or session.agent_version_id != run.agent_version_id
    ):
        raise ValueError("Scenario session scope mismatch")
    # This is a new isolated evaluation session, never a caller-chosen session.
    # The dataset's authenticated author owns only its scenario-created memories.
    if dataset.created_by is None:
        raise ValueError("Scenario needs an authenticated dataset author")
    guard(sql)
    session.created_by = dataset.created_by
    sql.commit()
    completed = list(JobLedger.assert_owner(sql, job).checkpoint.get("steps", []))
    memory_ids = dict(JobLedger.assert_owner(sql, job).checkpoint.get("memory_ids", {}))
    sql.commit()
    actual: str | None = next(
        (row.get("actual_text") for row in reversed(completed) if row["action"] == "message"), None
    )
    for index, step in enumerate(scenario.steps):
        if index < len(completed):
            continue
        guard(sql)
        sql.commit()  # Never hold an ownership lock across a provider call.
        record: dict[str, Any] = {"index": index, "action": step.action}
        if isinstance(step, MessageStep):
            key = f"evaluation:{run.id}:{case.id}:{index}"
            actual, error = None, None
            try:
                actual = await turn(
                    sql,
                    project_id=run.project_id,
                    session_id=session_id,
                    content=step.input_text,
                    trace_id=trace_id,
                    idempotency_key=key,
                    guard=guard,
                    execution_guard=dispatch_guard,
                )
            except AppError as exc:
                sql.rollback()
                error = exc.code
            # Takeover reuses the same request key: completed replies are loaded;
            # an uncertain request fails without replaying provider/tool effects.
            guard(sql)
            evidence = execution_evidence(sql, run.project_id, session_id, key)
            checks = check_constraints(step.constraints, evidence)
            checks["error"] = error == step.expected_error
            text_details: dict[str, Any] = {}
            if error is None and step.expected_error is None:
                grade = DeterministicGrader(step.grader).grade(
                    actual or "", step.expected, EvaluationService(sql)._tool_exchanges(session_id)
                )
                checks["answer"] = grade.passed
                text_details = grade.details
            record.update(
                actual_text=actual,
                error_code=error,
                evidence=evidence,
                checks=checks,
                grader=step.grader,
                grader_details=text_details,
                passed=all(checks.values()),
            )
        else:
            guard(sql)
            service = MemoryService(sql, run.project_id, run.agent_id, dataset.created_by)
            if step.action == "remember":
                view = service.create(
                    MemoryCreate(
                        session_id=session_id,
                        key=step.key,
                        category=step.category,
                        content=step.content or "",
                    )
                )
                memory_ids[step.key] = str(view.id)
            else:
                memory_id = UUID(memory_ids[step.key])
                prior = service.inspect(memory_id).item
                if prior.session_id != session_id or prior.scope != "session":
                    raise ValueError("Scenario memory scope mismatch")
                view = (
                    service.correct(
                        memory_id,
                        MemoryCorrect(expected_revision=prior.revision, content=step.content or ""),
                    )
                    if step.action == "correct"
                    else service.transition(
                        memory_id,
                        MemoryTransition(expected_revision=prior.revision, action="forget"),
                    )
                )
            record.update(
                memory_id=str(view.id),
                revision=view.revision,
                status=view.status,
                origin=view.origin,
                passed=view.status == ("forgotten" if step.action == "forget" else "active"),
            )
        completed.append(record)
        owned = JobLedger.assert_owner(sql, job)
        owned.checkpoint = {**owned.checkpoint, "steps": completed, "memory_ids": memory_ids}
        sql.commit()  # Memory mutation and its checkpoint commit atomically.
    passed = all(row["passed"] for row in completed)
    score = sum(row["passed"] for row in completed) / len(completed)
    return actual, score, passed, {"schema_version": 1, "steps": completed}
