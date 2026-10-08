"""Bounded content-free budget and invocation inspection."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import NotFoundError
from xymphony_api.execution_models import (
    ExecutionBudgetRow,
    ExecutionTurnLinkRow,
    ToolInvocationRow,
)
from xymphony_contracts.intelligence import IntelligencePolicy

router = APIRouter(
    prefix="/v1/projects/{project_id}/executions",
    tags=["execution-controls"],
    dependencies=[Depends(require_project_access)],
)


class InvocationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    invocation_id: str
    step_id: str | None
    tool_name: str
    input_hash: str
    idempotency_key: str
    attempt: int
    owner_generation: int | None
    status: str
    side_effect: str
    started_at: datetime | None
    ended_at: datetime | None
    result_metadata: dict[str, JsonValue]
    error_category: str | None


class ExecutionView(BaseModel):
    id: UUID
    session_id: UUID
    agent_version_id: UUID
    policy: IntelligencePolicy
    consumed: dict[str, int]
    deadline_at: datetime
    invocations: list[InvocationView]
    next_offset: int | None


@router.get("/{execution_id}", response_model=ExecutionView)
def inspect_execution(
    project_id: UUID,
    execution_id: UUID,
    offset: int = Query(default=0, ge=0),
    sql: Session = Depends(get_db_session),
) -> ExecutionView:
    link = sql.get(ExecutionTurnLinkRow, execution_id)
    if link is not None:
        execution_id = link.execution_id
    row = sql.scalar(
        select(ExecutionBudgetRow).where(
            ExecutionBudgetRow.id == execution_id, ExecutionBudgetRow.project_id == project_id
        )
    )
    if row is None:
        raise NotFoundError("Execution not found")
    invocations = list(
        sql.scalars(
            select(ToolInvocationRow)
            .where(ToolInvocationRow.execution_id == row.id)
            .order_by(ToolInvocationRow.invocation_id)
            .offset(offset)
            .limit(51)
        )
    )
    return ExecutionView(
        id=row.id,
        session_id=row.session_id,
        agent_version_id=row.agent_version_id,
        policy=IntelligencePolicy.model_validate(row.policy),
        consumed=row.consumed,
        deadline_at=row.deadline_at,
        invocations=[InvocationView.model_validate(r) for r in invocations[:50]],
        next_offset=offset + 50 if len(invocations) > 50 else None,
    )
