"""Read-only project execution investigation endpoint."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.models import ExecutionOperationRow

router = APIRouter(
    prefix="/v1/projects/{project_id}/execution",
    tags=["execution"],
    dependencies=[Depends(require_project_access)],
)


class OperationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    trace_id: str
    span_id: str
    parent_span_id: str | None
    session_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    deployment_id: UUID | None
    turn_id: UUID | None
    workflow_run_id: UUID | None
    workflow_node_id: str | None
    provider_call_id: str | None
    tool_call_id: str | None
    process_id: UUID | None
    worker_id: UUID | None
    assignment_generation: int | None
    kind: str
    status: str
    started_at: datetime
    duration_ms: int
    error_code: str | None
    attributes: dict[str, str | int | float | bool]


class OperationList(BaseModel):
    items: list[OperationView]
    next_offset: int | None = None


@router.get("/operations", response_model=OperationList)
def list_operations(
    project_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    session_id: UUID | None = None,
    turn_id: UUID | None = None,
    workflow_run_id: UUID | None = None,
    agent_id: UUID | None = None,
    agent_version_id: UUID | None = None,
    deployment_id: UUID | None = None,
    trace_id: str | None = Query(default=None, max_length=64),
    status: str | None = Query(default=None, max_length=16),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> OperationList:
    query = select(ExecutionOperationRow).where(ExecutionOperationRow.project_id == project_id)
    filters = {
        "session_id": session_id,
        "turn_id": turn_id,
        "workflow_run_id": workflow_run_id,
        "agent_id": agent_id,
        "agent_version_id": agent_version_id,
        "deployment_id": deployment_id,
        "trace_id": trace_id,
        "status": status,
    }
    for key, value in filters.items():
        if value is not None:
            query = query.where(getattr(ExecutionOperationRow, key) == value)
    if since is not None:
        query = query.where(ExecutionOperationRow.started_at >= since)
    if until is not None:
        query = query.where(ExecutionOperationRow.started_at <= until)
    rows = sql.scalars(
        query.order_by(ExecutionOperationRow.started_at.desc(), ExecutionOperationRow.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return OperationList(
        items=[OperationView.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )
