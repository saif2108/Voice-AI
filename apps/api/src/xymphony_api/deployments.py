"""Deployment pointer lifecycle over immutable published agent versions."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.claim_tool_policy import validate_claim_tool_policy
from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.mapping import version_to_contract
from xymphony_api.models import (
    AgentRow,
    AgentVersionRow,
    DeploymentRevisionRow,
    DeploymentRow,
    ProjectRow,
)


class DeploymentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    agent_id: UUID
    agent_version_id: UUID
    environment: str
    status: str
    revision: int
    created_at: datetime
    updated_at: datetime


class DeploymentRevisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    agent_version_id: UUID
    action: str
    status: str
    created_at: datetime


class CreateDeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: UUID
    agent_version_id: UUID
    environment: str = Field(default="development", min_length=1, max_length=64)


class PromoteDeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_version_id: UUID


class DeploymentService:
    def __init__(self, sql: SqlSession) -> None:
        self.sql = sql

    def _project(self, project_id: UUID) -> ProjectRow:
        row = self.sql.get(ProjectRow, project_id)
        if row is None:
            raise NotFoundError("Project not found")
        return row

    def _version(self, project_id: UUID, agent_id: UUID, version_id: UUID) -> AgentVersionRow:
        row = self.sql.scalar(
            select(AgentVersionRow).where(
                AgentVersionRow.id == version_id,
                AgentVersionRow.project_id == project_id,
                AgentVersionRow.agent_id == agent_id,
            )
        )
        if row is None:
            raise NotFoundError("Agent version not found")
        if row.status != "published":
            raise ConflictError("version_not_published", "Deployment requires a published version")
        validate_claim_tool_policy(version_to_contract(row))
        return row

    def create(
        self, project_id: UUID, body: CreateDeploymentRequest, *, created_by: UUID
    ) -> DeploymentRow:
        project = self._project(project_id)
        agent = self.sql.scalar(
            select(AgentRow).where(
                AgentRow.id == body.agent_id,
                AgentRow.project_id == project_id,
                AgentRow.organization_id == project.organization_id,
            )
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        self._version(project_id, body.agent_id, body.agent_version_id)
        existing = self.sql.scalar(
            select(DeploymentRow.id).where(
                DeploymentRow.project_id == project_id,
                DeploymentRow.agent_id == body.agent_id,
                DeploymentRow.environment == body.environment,
            )
        )
        if existing is not None:
            raise ConflictError("deployment_exists", "Deployment already exists for this target")
        row = DeploymentRow(
            organization_id=project.organization_id,
            project_id=project_id,
            agent_id=body.agent_id,
            agent_version_id=body.agent_version_id,
            environment=body.environment,
            status="draft",
            revision=1,
            created_by=created_by,
        )
        self.sql.add(row)
        self.sql.flush()
        self._revision(row, "create")
        return row

    def get(self, project_id: UUID, deployment_id: UUID, *, lock: bool = False) -> DeploymentRow:
        query = select(DeploymentRow).where(
            DeploymentRow.id == deployment_id, DeploymentRow.project_id == project_id
        )
        if lock:
            query = query.with_for_update()
        row = self.sql.scalar(query)
        if row is None:
            raise NotFoundError("Deployment not found")
        return row

    def list_deployments(
        self, project_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[DeploymentRow]:
        return list(
            self.sql.scalars(
                select(DeploymentRow)
                .where(DeploymentRow.project_id == project_id)
                .order_by(DeploymentRow.updated_at.desc(), DeploymentRow.id)
                .offset(offset)
                .limit(limit)
            ).all()
        )

    def history(
        self, project_id: UUID, deployment_id: UUID, *, limit: int = 100, offset: int = 0
    ) -> list[DeploymentRevisionRow]:
        self.get(project_id, deployment_id)
        return list(
            self.sql.scalars(
                select(DeploymentRevisionRow)
                .where(
                    DeploymentRevisionRow.project_id == project_id,
                    DeploymentRevisionRow.deployment_id == deployment_id,
                )
                .order_by(DeploymentRevisionRow.revision.desc())
                .offset(offset)
                .limit(limit)
            ).all()
        )

    def _revision(self, row: DeploymentRow, action: str) -> None:
        self.sql.add(
            DeploymentRevisionRow(
                deployment_id=row.id,
                project_id=row.project_id,
                agent_version_id=row.agent_version_id,
                revision=row.revision,
                action=action,
                status=row.status,
            )
        )
        self.sql.flush()

    def activate(self, project_id: UUID, deployment_id: UUID) -> DeploymentRow:
        row = self.get(project_id, deployment_id, lock=True)
        self._version(project_id, row.agent_id, row.agent_version_id)
        if row.status != "active":
            row.status = "active"
            row.revision += 1
            row.updated_at = datetime.now(UTC)
            self._revision(row, "activate")
        return row

    def pause(self, project_id: UUID, deployment_id: UUID) -> DeploymentRow:
        row = self.get(project_id, deployment_id, lock=True)
        if row.status != "paused":
            row.status = "paused"
            row.revision += 1
            row.updated_at = datetime.now(UTC)
            self._revision(row, "pause")
        return row

    def promote(self, project_id: UUID, deployment_id: UUID, version_id: UUID) -> DeploymentRow:
        row = self.get(project_id, deployment_id, lock=True)
        self._version(project_id, row.agent_id, version_id)
        if row.agent_version_id == version_id:
            raise ConflictError("deployment_same_version", "Version is already deployed")
        row.agent_version_id = version_id
        row.revision += 1
        row.updated_at = datetime.now(UTC)
        self._revision(row, "promote")
        return row

    def rollback(self, project_id: UUID, deployment_id: UUID) -> DeploymentRow:
        row = self.get(project_id, deployment_id, lock=True)
        prior = self.sql.scalar(
            select(DeploymentRevisionRow)
            .where(
                DeploymentRevisionRow.deployment_id == row.id,
                DeploymentRevisionRow.project_id == project_id,
                DeploymentRevisionRow.agent_version_id != row.agent_version_id,
            )
            .order_by(DeploymentRevisionRow.revision.desc())
            .limit(1)
        )
        if prior is None:
            raise ConflictError("no_rollback_version", "No earlier deployed version exists")
        self._version(project_id, row.agent_id, prior.agent_version_id)
        row.agent_version_id = prior.agent_version_id
        row.revision += 1
        row.updated_at = datetime.now(UTC)
        self._revision(row, "rollback")
        return row
