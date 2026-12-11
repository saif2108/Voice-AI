"""Pinned evaluation over the production text runtime, with fail-closed tools."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.deployments import DeploymentService
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.models import (
    AgentVersionRow,
    AgentVersionToolRow,
    ConversationMessageRow,
    EvaluationCaseRow,
    EvaluationDatasetRow,
    EvaluationResultRow,
    EvaluationRunRow,
    ProjectRow,
    SessionRow,
    WorkflowVersionRow,
)
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService
from xymphony_api.text_turn import run_text_turn
from xymphony_contracts.enums import Channel
from xymphony_contracts.workflow import WorkflowGraph, WorkflowNodeType

SAFE_EVALUATION_TOOLS = frozenset({"calculate", "get_current_time", "text_stats", "query_dataset"})
GRADERS = frozenset(
    {"exact", "normalized", "facts", "json_fields", "tool_call", "policy", "scenario"}
)


@dataclass(frozen=True)
class Grade:
    score: float
    passed: bool
    details: dict[str, Any]


class Grader(Protocol):
    def grade(
        self, actual: str, expected: dict[str, Any], tools: list[dict[str, Any]]
    ) -> Grade: ...


class DeterministicGrader:
    def __init__(self, kind: str) -> None:
        if kind not in GRADERS:
            raise ValueError("Unknown deterministic grader")
        self.kind = kind

    def grade(self, actual: str, expected: dict[str, Any], tools: list[dict[str, Any]]) -> Grade:
        if self.kind == "scenario":
            raise ValueError("Scenario grading requires persisted per-step execution evidence")
        if self.kind == "exact":
            matched = actual == expected.get("text")
            return Grade(float(matched), matched, {"match": matched})
        if self.kind == "normalized":

            def normalize(value: object) -> str:
                return " ".join(str(value).casefold().split())

            matched = normalize(actual) == normalize(expected.get("text", ""))
            return Grade(float(matched), matched, {"match": matched})
        if self.kind == "facts":
            facts = expected.get("facts", [])
            matches = {fact: fact.casefold() in actual.casefold() for fact in facts}
            score = sum(matches.values()) / len(facts) if facts else 0.0
            return Grade(score, bool(facts) and all(matches.values()), {"facts": matches})
        if self.kind == "json_fields":
            try:
                value = json.loads(actual)
            except (ValueError, TypeError):
                value = None
            fields = expected.get("fields", {})
            matches = {
                key: isinstance(value, dict) and value.get(key) == target
                for key, target in fields.items()
            }
            score = sum(matches.values()) / len(fields) if fields else 0.0
            return Grade(score, bool(fields) and all(matches.values()), {"fields": matches})
        if self.kind == "tool_call":
            name = expected.get("name")
            arguments = expected.get("arguments", {})
            matched = False
            for tool in tools:
                try:
                    parsed = json.loads(tool.get("arguments", "{}"))
                except (ValueError, TypeError):
                    continue
                if tool.get("name") == name and parsed == arguments:
                    matched = True
                    break
            return Grade(float(matched), matched, {"tool_name": name, "match": matched})
        forbidden = expected.get("forbidden", [])
        found = [phrase for phrase in forbidden if phrase.casefold() in actual.casefold()]
        matched = not found
        return Grade(float(matched), matched, {"forbidden_found": found})


def validate_expectation(grader: str, expected: dict[str, Any]) -> None:
    if grader not in GRADERS:
        raise ValueError("Unsupported grader")
    if grader == "scenario":
        from xymphony_api.evaluation_scenarios import MessageStep, Scenario

        try:
            scenario = Scenario.model_validate(expected)
        except ValidationError as exc:
            raise ValueError("Scenario must match the bounded steps/constraints schema") from exc
        if len(scenario.model_dump_json().encode()) > 32768:
            raise ValueError("Scenario definition exceeds 32768 bytes")
        for step in scenario.steps:
            if isinstance(step, MessageStep) and step.expected_error is None:
                validate_expectation(step.grader, step.expected)
    if grader in {"exact", "normalized"} and not isinstance(expected.get("text"), str):
        raise ValueError("Expected text is required")
    if grader == "facts":
        facts = expected.get("facts")
        if (
            not isinstance(facts, list)
            or not facts
            or not all(isinstance(item, str) and item for item in facts)
        ):
            raise ValueError("Expected facts must be a nonempty string list")
    if grader == "json_fields" and not isinstance(expected.get("fields"), dict):
        raise ValueError("Expected fields object is required")
    if grader == "tool_call" and (
        not isinstance(expected.get("name"), str)
        or not isinstance(expected.get("arguments", {}), dict)
    ):
        raise ValueError("Expected tool name and arguments are required")
    if grader == "policy" and not isinstance(expected.get("forbidden"), list):
        raise ValueError("Expected forbidden phrase list is required")


class DatasetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)


class CaseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_text: str = Field(min_length=1, max_length=8000)
    grader: str
    expected: dict[str, Any]


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: UUID | None = None
    agent_version_id: UUID | None = None
    deployment_id: UUID | None = None
    workflow_version_id: UUID | None = None


class DatasetView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_id: UUID
    name: str
    description: str
    created_at: datetime


class CaseView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    dataset_id: UUID
    input_text: str
    grader: str
    expected: dict[str, Any]


class RunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    dataset_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    deployment_id: UUID | None
    workflow_version_id: UUID | None
    status: str
    passed: int
    failed: int
    errors: int
    started_at: datetime
    ended_at: datetime | None


class ResultView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    case_id: UUID
    session_id: UUID | None
    trace_id: str | None
    actual_text: str | None
    score: float
    passed: bool
    grader: str
    expected: dict[str, Any]
    details: dict[str, Any]
    error_code: str | None


class EvaluationService:
    def __init__(self, sql: SqlSession) -> None:
        self.sql = sql

    def dataset(self, project_id: UUID, dataset_id: UUID) -> EvaluationDatasetRow:
        row = self.sql.scalar(
            select(EvaluationDatasetRow).where(
                EvaluationDatasetRow.id == dataset_id,
                EvaluationDatasetRow.project_id == project_id,
            )
        )
        if row is None:
            raise NotFoundError("Evaluation dataset not found")
        return row

    def run(self, project_id: UUID, run_id: UUID) -> EvaluationRunRow:
        row = self.sql.scalar(
            select(EvaluationRunRow).where(
                EvaluationRunRow.id == run_id,
                EvaluationRunRow.project_id == project_id,
            )
        )
        if row is None:
            raise NotFoundError("Evaluation run not found")
        return row

    def create_dataset(
        self, project_id: UUID, body: DatasetCreate, *, created_by: UUID
    ) -> EvaluationDatasetRow:
        project = self.sql.get(ProjectRow, project_id)
        if project is None:
            raise NotFoundError("Project not found")
        row = EvaluationDatasetRow(
            organization_id=project.organization_id,
            project_id=project_id,
            name=body.name,
            description=body.description,
            created_by=created_by,
        )
        self.sql.add(row)
        self.sql.flush()
        return row

    def add_case(self, project_id: UUID, dataset_id: UUID, body: CaseCreate) -> EvaluationCaseRow:
        self.dataset(project_id, dataset_id)
        try:
            validate_expectation(body.grader, body.expected)
        except ValueError as exc:
            raise AppError(code="invalid_grader", message=str(exc), status_code=422) from exc
        row = EvaluationCaseRow(
            dataset_id=dataset_id,
            project_id=project_id,
            input_text=body.input_text,
            grader=body.grader,
            expected=body.expected,
        )
        self.sql.add(row)
        self.sql.flush()
        return row

    def cases(
        self, project_id: UUID, dataset_id: UUID, *, limit: int = 21, offset: int = 0
    ) -> list[EvaluationCaseRow]:
        self.dataset(project_id, dataset_id)
        return list(
            self.sql.scalars(
                select(EvaluationCaseRow)
                .where(
                    EvaluationCaseRow.dataset_id == dataset_id,
                    EvaluationCaseRow.project_id == project_id,
                )
                .order_by(EvaluationCaseRow.created_at, EvaluationCaseRow.id)
                .offset(offset)
                .limit(limit)
            ).all()
        )

    def results(
        self, project_id: UUID, run_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[EvaluationResultRow]:
        self.run(project_id, run_id)
        return list(
            self.sql.scalars(
                select(EvaluationResultRow)
                .where(
                    EvaluationResultRow.run_id == run_id,
                    EvaluationResultRow.project_id == project_id,
                )
                .order_by(EvaluationResultRow.created_at, EvaluationResultRow.id)
                .offset(offset)
                .limit(limit)
            ).all()
        )

    def runs(
        self, project_id: UUID, dataset_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[EvaluationRunRow]:
        self.dataset(project_id, dataset_id)
        return list(
            self.sql.scalars(
                select(EvaluationRunRow)
                .where(
                    EvaluationRunRow.dataset_id == dataset_id,
                    EvaluationRunRow.project_id == project_id,
                )
                .order_by(EvaluationRunRow.started_at.desc(), EvaluationRunRow.id)
                .offset(offset)
                .limit(limit)
            ).all()
        )

    def _pinned_version(
        self, project_id: UUID, body: RunCreate
    ) -> tuple[AgentVersionRow, UUID | None]:
        deployment_id = body.deployment_id
        agent_id: UUID | None
        version_id: UUID | None
        if deployment_id is not None:
            deployment = DeploymentService(self.sql).get(project_id, deployment_id)
            if deployment.status != "active":
                raise ConflictError("deployment_inactive", "Deployment is not active")
            if body.agent_id is not None and body.agent_id != deployment.agent_id:
                raise ConflictError("deployment_agent_mismatch", "Agent does not match deployment")
            if body.agent_version_id is not None:
                raise ConflictError("deployment_version_conflict", "Deployment selects the version")
            agent_id = deployment.agent_id
            version_id = deployment.agent_version_id
        else:
            agent_id = body.agent_id
            version_id = body.agent_version_id
        if agent_id is None or version_id is None:
            raise ConflictError(
                "version_required", "Evaluation requires an exact published version"
            )
        version = DeploymentService(self.sql)._version(project_id, agent_id, version_id)
        return version, deployment_id

    def _assert_safe_tools(self, version: AgentVersionRow, workflow_id: UUID | None) -> None:
        names = {
            binding.get("tool_name")
            for binding in (version.tools or [])
            if binding.get("enabled", True)
        }
        associations = self.sql.scalars(
            select(AgentVersionToolRow).where(
                AgentVersionToolRow.agent_version_id == version.id,
                AgentVersionToolRow.enabled.is_(True),
            )
        ).all()
        for association in associations:
            definition = association.tool_definition
            if definition.enabled:
                names.add(definition.name)
        if workflow_id is not None:
            workflow = self.sql.scalar(
                select(WorkflowVersionRow).where(
                    WorkflowVersionRow.id == workflow_id,
                    WorkflowVersionRow.project_id == version.project_id,
                    WorkflowVersionRow.status == "published",
                )
            )
            if workflow is None:
                raise NotFoundError("Published workflow version not found")
            graph = WorkflowGraph.model_validate(workflow.graph)
            names.update(
                str(node.config["tool_name"])
                for node in graph.nodes
                if node.type == WorkflowNodeType.TOOL
            )
        unsafe = names - SAFE_EVALUATION_TOOLS
        if unsafe:
            raise ConflictError(
                "unsafe_evaluation_tools",
                "Evaluation cannot execute unapproved tools: "
                + ", ".join(sorted(str(name) for name in unsafe)),
            )

    def _tool_exchanges(self, session_id: UUID) -> list[dict[str, Any]]:
        row = self.sql.scalar(
            select(ConversationMessageRow)
            .where(
                ConversationMessageRow.session_id == session_id,
                ConversationMessageRow.role == "assistant",
            )
            .order_by(ConversationMessageRow.sequence.desc())
            .limit(1)
        )
        if row is None:
            return []
        exchanges: list[dict[str, Any]] = []
        for part in row.parts:
            metadata = part.get("metadata", {})
            if isinstance(metadata, dict):
                value = metadata.get("tool_exchanges", [])
                if isinstance(value, list):
                    exchanges.extend(item for item in value if isinstance(item, dict))
        return exchanges

    def enqueue(self, project_id: UUID, dataset_id: UUID, body: RunCreate) -> EvaluationRunRow:
        from xymphony_api.config import get_settings
        from xymphony_api.job_models import JobRow
        from xymphony_api.models import ProjectRow

        self.sql.execute(select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update())
        active = self.sql.scalar(
            select(func.count())
            .select_from(EvaluationRunRow)
            .where(
                EvaluationRunRow.project_id == project_id,
                EvaluationRunRow.status.in_(["queued", "running"]),
            )
        )
        if int(active or 0) >= min(2, get_settings().project_job_limit):
            raise ConflictError(
                "evaluation_capacity_exceeded", "Project evaluation capacity reached"
            )
        dataset = self.dataset(project_id, dataset_id)
        cases = self.cases(project_id, dataset_id)
        if not cases or len(cases) > 20:
            raise ConflictError("invalid_dataset_size", "Run between one and 20 cases")
        version, deployment_id = self._pinned_version(project_id, body)
        self._assert_safe_tools(version, body.workflow_version_id)
        run = EvaluationRunRow(
            dataset_id=dataset.id,
            organization_id=dataset.organization_id,
            project_id=project_id,
            agent_id=version.agent_id,
            agent_version_id=version.id,
            deployment_id=deployment_id,
            workflow_version_id=body.workflow_version_id,
            status="queued",
            passed=0,
            failed=0,
            errors=0,
        )
        self.sql.add(run)
        self.sql.flush()
        self.sql.add(
            JobRow(
                organization_id=dataset.organization_id,
                project_id=project_id,
                kind="evaluation",
                payload={"run_id": str(run.id), "case_ids": [str(case.id) for case in cases]},
            )
        )
        self.sql.flush()
        return run

    async def execute(
        self, project_id: UUID, dataset_id: UUID, body: RunCreate
    ) -> EvaluationRunRow:
        dataset = self.dataset(project_id, dataset_id)
        cases = self.cases(project_id, dataset_id)
        if not cases:
            raise ConflictError("empty_dataset", "Add an evaluation case before running")
        if len(cases) > 20:
            raise ConflictError("dataset_too_large", "Run at most 20 cases at once")
        if any(case.grader == "scenario" for case in cases):
            raise ConflictError(
                "scenario_requires_job", "Queue scenarios for durable step recovery"
            )
        version, deployment_id = self._pinned_version(project_id, body)
        self._assert_safe_tools(version, body.workflow_version_id)
        run = EvaluationRunRow(
            dataset_id=dataset.id,
            organization_id=dataset.organization_id,
            project_id=project_id,
            agent_id=version.agent_id,
            agent_version_id=version.id,
            deployment_id=deployment_id,
            workflow_version_id=body.workflow_version_id,
            status="running",
            passed=0,
            failed=0,
            errors=0,
        )
        self.sql.add(run)
        self.sql.commit()
        for case in cases:
            trace_id = uuid4().hex
            session_id: UUID | None = None
            actual: str | None = None
            error_code: str | None = None
            details: dict[str, Any] = {}
            score = 0.0
            passed = False
            try:
                session = SessionService(self.sql).create_session(
                    project_id,
                    SessionCreateRequest(
                        agent_id=version.agent_id,
                        agent_version_id=version.id,
                        workflow_version_id=body.workflow_version_id,
                        channel=Channel.PUBLIC_API,
                    ),
                )
                session_id = session.id
                if deployment_id is not None:
                    session_row = self.sql.get(SessionRow, session_id)
                    assert session_row is not None
                    session_row.deployment_id = deployment_id
                self.sql.commit()
                actual = await run_text_turn(
                    self.sql,
                    project_id=project_id,
                    session_id=session_id,
                    content=case.input_text,
                    trace_id=trace_id,
                )
                grade = DeterministicGrader(case.grader).grade(
                    actual, case.expected, self._tool_exchanges(session_id)
                )
                score, passed, details = grade.score, grade.passed, grade.details
            except Exception as exc:
                self.sql.rollback()
                error_code = getattr(exc, "code", type(exc).__name__)
                details = {"error": str(error_code)[:128]}
                run.errors += 1
            else:
                if passed:
                    run.passed += 1
                else:
                    run.failed += 1
            self.sql.add(
                EvaluationResultRow(
                    run_id=run.id,
                    case_id=case.id,
                    project_id=project_id,
                    session_id=session_id,
                    trace_id=trace_id if session_id else None,
                    actual_text=actual,
                    score=score,
                    passed=passed,
                    grader=case.grader,
                    expected=case.expected,
                    details=details,
                    error_code=str(error_code)[:128] if error_code else None,
                )
            )
            self.sql.commit()
        run.status = "partial" if run.errors else "completed"
        run.ended_at = datetime.now(UTC)
        self.sql.commit()
        return run
