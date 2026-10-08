"""Scoped public action plans, recovery and cancellation; no hidden reasoning."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.execution_models import (
    ExecutionBudgetRow,
    ExecutionTurnLinkRow,
    ToolInvocationRow,
)
from xymphony_api.mapping import version_to_contract
from xymphony_api.models import AgentVersionRow, TurnReceiptRow
from xymphony_api.plan_models import PlanExecutionRow, PlanRevisionRow, PlanStepRow
from xymphony_contracts.planning import Plan, validate_plan
from xymphony_contracts.workflow import WorkflowRun, WorkflowRunStatus

router = APIRouter(
    prefix="/v1/projects/{project_id}/plans",
    tags=["plans"],
    dependencies=[Depends(require_project_access)],
)


class StepView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step_id: str
    status: str
    attempt: int


class PlanView(BaseModel):
    id: UUID
    session_id: UUID
    agent_version_id: UUID
    revision: int
    status: str
    definition: Plan
    checkpoint: WorkflowRun
    steps: list[StepView]


class ReplanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    definition: Plan


class RevisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision: int
    definition: Plan
    created_at: datetime


def row_for(
    sql: Session, project_id: UUID, plan_id: UUID, *, lock: bool = False
) -> PlanExecutionRow:
    query = select(PlanExecutionRow).where(
        PlanExecutionRow.id == plan_id, PlanExecutionRow.project_id == project_id
    )
    if lock:
        query = query.with_for_update()
    row = sql.scalar(query)
    if row is None:
        raise NotFoundError("Plan not found")
    return row


def view(sql: Session, row: PlanExecutionRow) -> PlanView:
    return PlanView(
        id=row.id,
        session_id=row.session_id,
        agent_version_id=row.agent_version_id,
        revision=row.revision,
        status=row.status,
        definition=Plan.model_validate(row.definition),
        checkpoint=WorkflowRun.model_validate(row.checkpoint),
        steps=[
            StepView.model_validate(s)
            for s in sql.scalars(
                select(PlanStepRow)
                .where(PlanStepRow.plan_id == row.id)
                .order_by(PlanStepRow.step_id)
            )
        ],
    )


@router.get("", response_model=list[PlanView])
def list_plans(
    project_id: UUID,
    session_id: UUID,
    offset: int = Query(0, ge=0),
    sql: Session = Depends(get_db_session),
) -> list[PlanView]:
    rows = sql.scalars(
        select(PlanExecutionRow)
        .where(PlanExecutionRow.project_id == project_id, PlanExecutionRow.session_id == session_id)
        .order_by(PlanExecutionRow.created_at.desc())
        .offset(offset)
        .limit(20)
    )
    return [view(sql, row) for row in rows]


@router.get("/{plan_id}", response_model=PlanView)
def inspect_plan(
    project_id: UUID, plan_id: UUID, sql: Session = Depends(get_db_session)
) -> PlanView:
    return view(sql, row_for(sql, project_id, plan_id))


@router.get("/{plan_id}/revisions", response_model=list[RevisionView])
def revisions(
    project_id: UUID,
    plan_id: UUID,
    offset: int = Query(0, ge=0),
    sql: Session = Depends(get_db_session),
) -> list[RevisionView]:
    row_for(sql, project_id, plan_id)
    return [
        RevisionView.model_validate(row)
        for row in sql.scalars(
            select(PlanRevisionRow)
            .where(PlanRevisionRow.plan_id == plan_id)
            .order_by(PlanRevisionRow.revision.desc())
            .offset(offset)
            .limit(20)
        )
    ]


@router.post("/{plan_id}/cancel", response_model=PlanView)
def cancel_plan(
    project_id: UUID, plan_id: UUID, sql: Session = Depends(get_db_session)
) -> PlanView:
    row = row_for(sql, project_id, plan_id, lock=True)
    if row.status == "completed":
        raise ConflictError("plan_completed", "Completed work cannot be cancelled")
    row.status = "cancelled"
    run = WorkflowRun.model_validate(row.checkpoint)
    now = datetime.now(UTC)
    row.checkpoint = run.model_copy(
        update={"status": WorkflowRunStatus.CANCELLED, "updated_at": now, "ended_at": now}
    ).model_dump(mode="json")
    row.updated_at = now
    return view(sql, row)


def inactive(sql: Session, row: PlanExecutionRow) -> None:
    receipts = list(
        sql.scalars(
            select(TurnReceiptRow)
            .join(ExecutionTurnLinkRow, ExecutionTurnLinkRow.turn_id == TurnReceiptRow.id)
            .where(
                ExecutionTurnLinkRow.execution_id == row.id,
                TurnReceiptRow.status.in_(["accepted", "running"]),
            )
        )
    )
    now = datetime.now(UTC)
    if any(receipt.lease_expires_at > now for receipt in receipts):
        raise ConflictError("plan_active", "Wait for the admitted turn to finish or expire")
    for receipt in receipts:
        receipt.status = "uncertain"
    if sql.scalar(
        select(PlanStepRow.step_id)
        .where(PlanStepRow.plan_id == row.id, PlanStepRow.status.in_(["running", "uncertain"]))
        .limit(1)
    ) or sql.scalar(
        select(ToolInvocationRow.invocation_id)
        .where(
            ToolInvocationRow.execution_id == row.id,
            ToolInvocationRow.status.in_(["running", "uncertain"]),
        )
        .limit(1)
    ):
        raise ConflictError(
            "plan_uncertain",
            "An interrupted step requires review and cannot be automatically replayed",
        )


@router.post("/{plan_id}/recover", response_model=PlanView)
def recover_plan(
    project_id: UUID, plan_id: UUID, sql: Session = Depends(get_db_session)
) -> PlanView:
    row = row_for(sql, project_id, plan_id, lock=True)
    if row.status not in {"running", "paused"}:
        raise ConflictError(
            "plan_not_recoverable", "Only a plan interrupted between steps can resume"
        )
    inactive(sql, row)
    budget = sql.get(ExecutionBudgetRow, row.id, with_for_update=True)
    if budget is None or budget.deadline_at <= datetime.now(UTC):
        raise ConflictError("execution_deadline", "Original execution deadline has expired")
    run = WorkflowRun.model_validate(row.checkpoint)
    row.status = "paused"
    row.checkpoint = run.model_copy(update={"status": WorkflowRunStatus.PAUSED}).model_dump(
        mode="json"
    )
    return view(sql, row)


@router.post("/{plan_id}/replan", response_model=PlanView)
def replan(
    project_id: UUID, plan_id: UUID, body: ReplanRequest, sql: Session = Depends(get_db_session)
) -> PlanView:
    row = row_for(sql, project_id, plan_id, lock=True)
    if row.revision != body.expected_revision or row.status not in {"failed", "paused"}:
        raise ConflictError(
            "plan_revision_conflict", "Only the current safely stopped plan can be revised"
        )
    inactive(sql, row)
    version = sql.get(AgentVersionRow, row.agent_version_id)
    assert version is not None
    snapshot = version_to_contract(version)
    assert snapshot.intelligence is not None
    policy = snapshot.intelligence
    errors = validate_plan(
        body.definition,
        allowed_tools={t.tool_name for t in snapshot.tools if t.enabled},
        max_steps=policy.planning.max_steps,
    )
    if errors:
        raise ConflictError("invalid_plan", "; ".join(errors))
    run = WorkflowRun.model_validate(row.checkpoint)
    previous = Plan.model_validate(row.definition)
    before = {n.id: n for n in previous.graph.nodes}
    after = {n.id: n for n in body.definition.graph.nodes}
    if any(after.get(step) != before[step] for step in run.completed_node_ids):
        raise ConflictError("completed_step_changed", "Completed plan steps must remain identical")
    if run.current_node_id not in after:
        raise ConflictError("pending_step_missing", "Keep the current pending step identity")
    budget = sql.get(ExecutionBudgetRow, row.id, with_for_update=True)
    if budget is None or budget.consumed.get("replans", 0) >= policy.planning.max_replans:
        raise ConflictError("replan_budget_exhausted", "Replan budget exhausted")
    if budget.deadline_at <= datetime.now(UTC):
        raise ConflictError("execution_deadline", "Original execution deadline has expired")
    budget.consumed = {**budget.consumed, "replans": budget.consumed.get("replans", 0) + 1}
    row.revision += 1
    row.definition = body.definition.model_dump(mode="json")
    row.status = "paused"
    row.checkpoint = run.model_copy(
        update={"status": WorkflowRunStatus.PAUSED, "error_code": None, "ended_at": None}
    ).model_dump(mode="json")
    sql.add(PlanRevisionRow(plan_id=row.id, revision=row.revision, definition=row.definition))
    return view(sql, row)
