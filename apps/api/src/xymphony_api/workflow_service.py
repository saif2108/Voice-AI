"""Project-scoped workflow control plane and immutable published versions."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.models import ProjectRow, SessionRow, WorkflowRow, WorkflowVersionRow
from xymphony_api.repositories import TenantRepository
from xymphony_contracts.workflow import (
    Workflow,
    WorkflowGraph,
    WorkflowVersion,
    WorkflowVersionStatus,
    validate_workflow_graph,
)

logger = logging.getLogger(__name__)


def workflow_contract(row: WorkflowRow) -> Workflow:
    return Workflow(
        id=row.id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        name=row.name,
        description=row.description,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def version_contract(row: WorkflowVersionRow) -> WorkflowVersion:
    return WorkflowVersion(
        id=row.id,
        workflow_id=row.workflow_id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        version_n=row.version_n,
        status=WorkflowVersionStatus(row.status),
        graph=WorkflowGraph.model_validate(row.graph),
        created_at=row.created_at,
        published_at=row.published_at,
    )


class WorkflowService:
    def __init__(self, sql: Session) -> None:
        self._sql = sql
        self._tenants = TenantRepository(sql)

    def _project(self, project_id: UUID) -> ProjectRow:
        project = self._tenants.get_project(project_id)
        if project is None:
            raise NotFoundError("Project not found")
        return project

    def _workflow(self, project_id: UUID, workflow_id: UUID) -> WorkflowRow:
        project = self._project(project_id)
        row = self._sql.scalar(
            select(WorkflowRow).where(
                WorkflowRow.id == workflow_id,
                WorkflowRow.project_id == project.id,
                WorkflowRow.organization_id == project.organization_id,
            )
        )
        if row is None:
            raise NotFoundError("Workflow not found")
        return row

    def _version(
        self, project_id: UUID, workflow_id: UUID, version_id: UUID, *, lock: bool = False
    ) -> WorkflowVersionRow:
        workflow = self._workflow(project_id, workflow_id)
        query = select(WorkflowVersionRow).where(
            WorkflowVersionRow.id == version_id,
            WorkflowVersionRow.workflow_id == workflow.id,
            WorkflowVersionRow.project_id == project_id,
        )
        if lock:
            query = query.with_for_update()
        row = self._sql.scalar(query)
        if row is None:
            raise NotFoundError("Workflow version not found")
        return row

    def create(
        self, project_id: UUID, name: str, description: str = "", *, created_by: UUID | None = None
    ) -> Workflow:
        project = self._project(project_id)
        duplicate = self._sql.scalar(
            select(WorkflowRow.id).where(
                WorkflowRow.project_id == project.id, WorkflowRow.name == name
            )
        )
        if duplicate is not None:
            raise ConflictError("workflow_name_exists", "A workflow with this name already exists")
        now = datetime.now(UTC)
        row = WorkflowRow(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=project.id,
            name=name,
            description=description,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._sql.add(row)
        self._sql.flush()
        logger.info(
            "workflow_created", extra={"project_id": str(project_id), "workflow_id": str(row.id)}
        )
        return workflow_contract(row)

    def list_workflows(
        self, project_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[Workflow]:
        project = self._project(project_id)
        rows = self._sql.scalars(
            select(WorkflowRow)
            .where(
                WorkflowRow.project_id == project.id,
                WorkflowRow.organization_id == project.organization_id,
            )
            .order_by(WorkflowRow.updated_at.desc(), WorkflowRow.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [workflow_contract(row) for row in rows]

    def get(self, project_id: UUID, workflow_id: UUID) -> Workflow:
        return workflow_contract(self._workflow(project_id, workflow_id))

    def update(
        self,
        project_id: UUID,
        workflow_id: UUID,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> Workflow:
        row = self._workflow(project_id, workflow_id)
        if name is not None and name != row.name:
            duplicate = self._sql.scalar(
                select(WorkflowRow.id).where(
                    WorkflowRow.project_id == project_id, WorkflowRow.name == name
                )
            )
            if duplicate is not None:
                raise ConflictError(
                    "workflow_name_exists", "A workflow with this name already exists"
                )
            row.name = name
        if description is not None:
            row.description = description
        row.updated_at = datetime.now(UTC)
        self._sql.flush()
        return workflow_contract(row)

    def delete(self, project_id: UUID, workflow_id: UUID) -> None:
        row = self._workflow(project_id, workflow_id)
        bound_session = self._sql.scalar(
            select(SessionRow.id)
            .join(WorkflowVersionRow, SessionRow.workflow_version_id == WorkflowVersionRow.id)
            .where(WorkflowVersionRow.workflow_id == workflow_id)
            .limit(1)
        )
        if bound_session is not None:
            raise ConflictError(
                "workflow_in_use", "A session uses this workflow; it cannot be deleted"
            )
        self._sql.delete(row)
        self._sql.flush()

    def create_draft(self, project_id: UUID, workflow_id: UUID) -> WorkflowVersion:
        workflow = self._workflow(project_id, workflow_id)
        self._sql.refresh(workflow, with_for_update=True)
        latest = self._sql.scalar(
            select(WorkflowVersionRow)
            .where(WorkflowVersionRow.workflow_id == workflow.id)
            .order_by(WorkflowVersionRow.version_n.desc())
            .limit(1)
        )
        next_number = (latest.version_n + 1) if latest is not None else 1
        graph = latest.graph if latest is not None else {"nodes": [], "edges": []}
        now = datetime.now(UTC)
        row = WorkflowVersionRow(
            id=uuid4(),
            workflow_id=workflow.id,
            organization_id=workflow.organization_id,
            project_id=workflow.project_id,
            version_n=next_number,
            status=WorkflowVersionStatus.DRAFT.value,
            graph=graph,
            created_at=now,
        )
        self._sql.add(row)
        workflow.updated_at = now
        self._sql.flush()
        return version_contract(row)

    def list_versions(
        self, project_id: UUID, workflow_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[WorkflowVersion]:
        workflow = self._workflow(project_id, workflow_id)
        rows = self._sql.scalars(
            select(WorkflowVersionRow)
            .where(WorkflowVersionRow.workflow_id == workflow.id)
            .order_by(WorkflowVersionRow.version_n.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [version_contract(row) for row in rows]

    def get_version(self, project_id: UUID, workflow_id: UUID, version_id: UUID) -> WorkflowVersion:
        return version_contract(self._version(project_id, workflow_id, version_id))

    def save_draft(
        self, project_id: UUID, workflow_id: UUID, version_id: UUID, graph: WorkflowGraph
    ) -> WorkflowVersion:
        row = self._version(project_id, workflow_id, version_id, lock=True)
        if row.status != WorkflowVersionStatus.DRAFT.value:
            raise ConflictError(
                "workflow_version_immutable", "Published workflow versions are immutable"
            )
        row.graph = graph.model_dump(mode="json")
        self._sql.flush()
        return version_contract(row)

    def validate(self, project_id: UUID, workflow_id: UUID, version_id: UUID) -> tuple[str, ...]:
        row = self._version(project_id, workflow_id, version_id)
        return validate_workflow_graph(WorkflowGraph.model_validate(row.graph))

    def publish(self, project_id: UUID, workflow_id: UUID, version_id: UUID) -> WorkflowVersion:
        row = self._version(project_id, workflow_id, version_id, lock=True)
        if row.status != WorkflowVersionStatus.DRAFT.value:
            raise ConflictError(
                "workflow_version_immutable", "This workflow version is already published"
            )
        errors = validate_workflow_graph(WorkflowGraph.model_validate(row.graph))
        if errors:
            raise ConflictError("workflow_invalid", "; ".join(errors))
        row.status = WorkflowVersionStatus.PUBLISHED.value
        row.published_at = datetime.now(UTC)
        self._sql.flush()
        logger.info(
            "workflow_published",
            extra={
                "project_id": str(project_id),
                "workflow_id": str(workflow_id),
                "workflow_version_id": str(version_id),
            },
        )
        return version_contract(row)
