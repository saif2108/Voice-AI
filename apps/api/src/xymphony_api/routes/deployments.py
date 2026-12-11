"""Project-scoped deployment lifecycle and worker status."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.deployments import (
    CreateDeploymentRequest,
    DeploymentRevisionView,
    DeploymentService,
    DeploymentView,
    PromoteDeploymentRequest,
)
from xymphony_api.deps import get_db_session
from xymphony_api.models import SessionRow, WorkerAssignmentRow, WorkerRow

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["deployments"],
    dependencies=[Depends(require_project_access)],
)


class DeploymentList(BaseModel):
    items: list[DeploymentView]
    next_offset: int | None = None


class DeploymentHistory(BaseModel):
    items: list[DeploymentRevisionView]
    next_offset: int | None = None


class DeploymentStatus(BaseModel):
    deployment: DeploymentView
    pinned_sessions: int
    active_sessions: int


class WorkerStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    identity: str
    status: str
    capacity: int
    heartbeat_at: datetime
    lease_expires_at: datetime
    stale: bool
    assigned_session_ids: list[UUID]


class WorkerList(BaseModel):
    items: list[WorkerStatus]
    next_offset: int | None = None


@router.post("/deployments", response_model=DeploymentView, status_code=status.HTTP_201_CREATED)
def create_deployment(
    project_id: UUID,
    body: CreateDeploymentRequest,
    sql: SqlSession = Depends(get_db_session),
    user_id: UUID = Depends(current_user_id),
) -> DeploymentView:
    return DeploymentView.model_validate(
        DeploymentService(sql).create(project_id, body, created_by=user_id)
    )


@router.get("/deployments", response_model=DeploymentList)
def list_deployments(
    project_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> DeploymentList:
    rows = DeploymentService(sql).list_deployments(project_id, limit=limit + 1, offset=offset)
    return DeploymentList(
        items=[DeploymentView.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get("/deployments/{deployment_id}", response_model=DeploymentView)
def get_deployment(
    project_id: UUID, deployment_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DeploymentView:
    return DeploymentView.model_validate(DeploymentService(sql).get(project_id, deployment_id))


@router.get("/deployments/{deployment_id}/history", response_model=DeploymentHistory)
def deployment_history(
    project_id: UUID,
    deployment_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> DeploymentHistory:
    rows = DeploymentService(sql).history(project_id, deployment_id, limit=limit + 1, offset=offset)
    return DeploymentHistory(
        items=[DeploymentRevisionView.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get("/deployments/{deployment_id}/status", response_model=DeploymentStatus)
def deployment_status(
    project_id: UUID, deployment_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DeploymentStatus:
    row = DeploymentService(sql).get(project_id, deployment_id)
    pinned = sql.scalar(
        select(func.count())
        .select_from(SessionRow)
        .where(
            SessionRow.project_id == project_id,
            SessionRow.deployment_id == deployment_id,
        )
    )
    active = sql.scalar(
        select(func.count())
        .select_from(SessionRow)
        .where(
            SessionRow.project_id == project_id,
            SessionRow.deployment_id == deployment_id,
            SessionRow.status.in_(["initializing", "active"]),
        )
    )
    return DeploymentStatus(
        deployment=DeploymentView.model_validate(row),
        pinned_sessions=int(pinned or 0),
        active_sessions=int(active or 0),
    )


@router.post("/deployments/{deployment_id}/activate", response_model=DeploymentView)
def activate_deployment(
    project_id: UUID, deployment_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DeploymentView:
    return DeploymentView.model_validate(DeploymentService(sql).activate(project_id, deployment_id))


@router.post("/deployments/{deployment_id}/pause", response_model=DeploymentView)
def pause_deployment(
    project_id: UUID, deployment_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DeploymentView:
    return DeploymentView.model_validate(DeploymentService(sql).pause(project_id, deployment_id))


@router.post("/deployments/{deployment_id}/promote", response_model=DeploymentView)
def promote_deployment(
    project_id: UUID,
    deployment_id: UUID,
    body: PromoteDeploymentRequest,
    sql: SqlSession = Depends(get_db_session),
) -> DeploymentView:
    return DeploymentView.model_validate(
        DeploymentService(sql).promote(project_id, deployment_id, body.agent_version_id)
    )


@router.post("/deployments/{deployment_id}/rollback", response_model=DeploymentView)
def rollback_deployment(
    project_id: UUID, deployment_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DeploymentView:
    return DeploymentView.model_validate(DeploymentService(sql).rollback(project_id, deployment_id))


@router.get("/workers", response_model=WorkerList)
def list_workers(
    project_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=100, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> WorkerList:
    now = datetime.now(UTC)
    workers = sql.scalars(
        select(WorkerRow)
        .where(WorkerRow.project_id == project_id)
        .order_by(WorkerRow.heartbeat_at.desc(), WorkerRow.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    assignments = sql.execute(
        select(WorkerAssignmentRow.worker_id, WorkerAssignmentRow.session_id).where(
            WorkerAssignmentRow.project_id == project_id,
            WorkerAssignmentRow.lease_expires_at > now,
            WorkerAssignmentRow.worker_id.in_([row.id for row in workers[:limit]]),
        )
    ).all()
    by_worker: dict[UUID, list[UUID]] = {}
    for worker_id, session_id in assignments:
        by_worker.setdefault(worker_id, []).append(session_id)
    return WorkerList(
        items=[
            WorkerStatus(
                id=row.id,
                identity=row.identity,
                status=row.status,
                capacity=row.capacity,
                heartbeat_at=row.heartbeat_at,
                lease_expires_at=row.lease_expires_at,
                stale=row.lease_expires_at <= now,
                assigned_session_ids=by_worker.get(row.id, []),
            )
            for row in workers[:limit]
        ],
        next_offset=offset + limit if len(workers) > limit else None,
    )
