"""Workflow management endpoints under the existing project authorization boundary."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.workflow_service import WorkflowService
from xymphony_contracts.workflow import Workflow, WorkflowGraph, WorkflowVersion

router = APIRouter(
    prefix="/v1/projects/{project_id}/workflows",
    tags=["workflows"],
    dependencies=[Depends(require_project_access)],
)


class WorkflowCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)


class WorkflowUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)


class WorkflowListResponse(BaseModel):
    items: list[Workflow]
    next_offset: int | None = None


class WorkflowVersionListResponse(BaseModel):
    items: list[WorkflowVersion]
    next_offset: int | None = None


class WorkflowValidationResponse(BaseModel):
    valid: bool
    errors: tuple[str, ...]


@router.post("", response_model=Workflow, status_code=status.HTTP_201_CREATED)
def create_workflow(
    project_id: UUID,
    body: WorkflowCreateRequest,
    sql: SqlSession = Depends(get_db_session),
    user_id: UUID = Depends(current_user_id),
) -> Workflow:
    return WorkflowService(sql).create(project_id, body.name, body.description, created_by=user_id)


@router.get("", response_model=WorkflowListResponse)
def list_workflows(
    project_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> WorkflowListResponse:
    rows = WorkflowService(sql).list_workflows(project_id, limit=limit + 1, offset=offset)
    return WorkflowListResponse(
        items=rows[:limit], next_offset=offset + limit if len(rows) > limit else None
    )


@router.get("/{workflow_id}", response_model=Workflow)
def get_workflow(
    project_id: UUID, workflow_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> Workflow:
    return WorkflowService(sql).get(project_id, workflow_id)


@router.patch("/{workflow_id}", response_model=Workflow)
def update_workflow(
    project_id: UUID,
    workflow_id: UUID,
    body: WorkflowUpdateRequest,
    sql: SqlSession = Depends(get_db_session),
) -> Workflow:
    return WorkflowService(sql).update(
        project_id, workflow_id, name=body.name, description=body.description
    )


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(
    project_id: UUID, workflow_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> None:
    WorkflowService(sql).delete(project_id, workflow_id)


@router.post(
    "/{workflow_id}/versions",
    response_model=WorkflowVersion,
    status_code=status.HTTP_201_CREATED,
)
def create_draft(
    project_id: UUID, workflow_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> WorkflowVersion:
    return WorkflowService(sql).create_draft(project_id, workflow_id)


@router.get("/{workflow_id}/versions", response_model=WorkflowVersionListResponse)
def list_versions(
    project_id: UUID,
    workflow_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> WorkflowVersionListResponse:
    rows = WorkflowService(sql).list_versions(
        project_id, workflow_id, limit=limit + 1, offset=offset
    )
    return WorkflowVersionListResponse(
        items=rows[:limit], next_offset=offset + limit if len(rows) > limit else None
    )


@router.get("/{workflow_id}/versions/{version_id}", response_model=WorkflowVersion)
def get_version(
    project_id: UUID,
    workflow_id: UUID,
    version_id: UUID,
    sql: SqlSession = Depends(get_db_session),
) -> WorkflowVersion:
    return WorkflowService(sql).get_version(project_id, workflow_id, version_id)


@router.put("/{workflow_id}/versions/{version_id}", response_model=WorkflowVersion)
def save_draft(
    project_id: UUID,
    workflow_id: UUID,
    version_id: UUID,
    graph: WorkflowGraph,
    sql: SqlSession = Depends(get_db_session),
) -> WorkflowVersion:
    return WorkflowService(sql).save_draft(project_id, workflow_id, version_id, graph)


@router.post(
    "/{workflow_id}/versions/{version_id}/validate",
    response_model=WorkflowValidationResponse,
)
def validate_version(
    project_id: UUID,
    workflow_id: UUID,
    version_id: UUID,
    sql: SqlSession = Depends(get_db_session),
) -> WorkflowValidationResponse:
    errors = WorkflowService(sql).validate(project_id, workflow_id, version_id)
    return WorkflowValidationResponse(valid=not errors, errors=errors)


@router.post("/{workflow_id}/versions/{version_id}/publish", response_model=WorkflowVersion)
def publish_version(
    project_id: UUID,
    workflow_id: UUID,
    version_id: UUID,
    sql: SqlSession = Depends(get_db_session),
) -> WorkflowVersion:
    return WorkflowService(sql).publish(project_id, workflow_id, version_id)
