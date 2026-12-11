"""Durable workflow run checkpoints independent of request or voice connections."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as SqlSession
from sqlalchemy.orm import sessionmaker

from xymphony_api.errors import ConflictError
from xymphony_api.models import WorkflowRunRow
from xymphony_api.persistence.scoped import Guard
from xymphony_contracts.grounding import GroundingSource
from xymphony_contracts.workflow import WorkflowRun, WorkflowRunStatus


def run_contract(row: WorkflowRunRow) -> WorkflowRun:
    return WorkflowRun(
        id=row.id,
        organization_id=row.organization_id,
        project_id=row.project_id,
        session_id=row.session_id,
        workflow_version_id=row.workflow_version_id,
        status=WorkflowRunStatus(row.status),
        current_node_id=row.current_node_id,
        completed_node_ids=tuple(row.completed_node_ids),
        grounding_sources=tuple(GroundingSource.model_validate(v) for v in row.grounding_sources),
        outputs=row.outputs,
        variables=row.variables,
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
        ended_at=row.ended_at,
    )


class PostgresWorkflowRunStore:
    """Commits each node checkpoint in its own transaction."""

    def __init__(
        self,
        session_factory: sessionmaker[SqlSession],
        *,
        organization_id: UUID,
        project_id: UUID,
        guard: Guard | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._organization_id = organization_id
        self._project_id = project_id
        self._guard = guard

    def active_run(self, session_id: UUID, workflow_version_id: UUID) -> WorkflowRun | None:
        with self._session_factory.begin() as sql:
            if self._guard:
                self._guard(sql)
            row = sql.scalar(
                select(WorkflowRunRow)
                .where(
                    WorkflowRunRow.session_id == session_id,
                    WorkflowRunRow.workflow_version_id == workflow_version_id,
                    WorkflowRunRow.organization_id == self._organization_id,
                    WorkflowRunRow.project_id == self._project_id,
                    WorkflowRunRow.status.in_(
                        [WorkflowRunStatus.RUNNING.value, WorkflowRunStatus.PAUSED.value]
                    ),
                )
                .order_by(WorkflowRunRow.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if row is None:
                return None
            if row.status == WorkflowRunStatus.RUNNING.value:
                raise ConflictError(
                    "workflow_run_active", "A workflow run is already active in this session"
                )
            row.status = WorkflowRunStatus.RUNNING.value
            row.updated_at = datetime.now(UTC)
            return run_contract(row)

    def save(self, run: WorkflowRun) -> None:
        if run.organization_id != self._organization_id or run.project_id != self._project_id:
            raise ValueError("workflow run is outside the configured project")
        try:
            with self._session_factory.begin() as sql:
                if self._guard:
                    self._guard(sql)
                row = sql.get(WorkflowRunRow, run.id, with_for_update=True)
                if row is None:
                    row = WorkflowRunRow(
                        id=run.id,
                        organization_id=run.organization_id,
                        project_id=run.project_id,
                        session_id=run.session_id,
                        workflow_version_id=run.workflow_version_id,
                        created_at=run.created_at,
                    )
                    sql.add(row)
                elif (
                    row.session_id != run.session_id
                    or row.workflow_version_id != run.workflow_version_id
                    or row.organization_id != run.organization_id
                    or row.project_id != run.project_id
                ):
                    raise ValueError("workflow run identity cannot change")
                row.status = run.status.value
                row.current_node_id = run.current_node_id
                row.completed_node_ids = list(run.completed_node_ids)
                row.grounding_sources = [v.model_dump(mode="json") for v in run.grounding_sources]
                row.outputs = dict(run.outputs)
                row.variables = dict(run.variables)
                row.error_code = run.error_code
                row.updated_at = run.updated_at
                row.ended_at = run.ended_at
        except IntegrityError as exc:
            raise ConflictError(
                "workflow_run_active", "A workflow run is already active in this session"
            ) from exc
