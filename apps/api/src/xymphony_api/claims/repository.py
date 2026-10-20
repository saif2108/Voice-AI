"""Scoped claim persistence. Authorization locks precede aggregate locks on writes."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.claims.models import (
    ClaimFormRow,
    ClaimOperationRow,
    ClaimRequestRow,
    ClaimSchemaRow,
    ClaimSessionRow,
)
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow


class ClaimRepository:
    def __init__(self, sql: Session, project_id: UUID, actor_id: UUID | None) -> None:
        self.sql, self.project_id, self.actor_id = sql, project_id, actor_id

    def authorize(self, *, write: bool = False) -> tuple[UUID, str]:
        query = (
            select(ProjectRow.organization_id, MembershipRow.role)
            .join(MembershipRow, MembershipRow.organization_id == ProjectRow.organization_id)
            .where(ProjectRow.id == self.project_id, MembershipRow.user_id == self.actor_id)
        )
        if write:
            # Match existing RBAC's organization lock, protecting membership and
            # same-project request-key admission in direct service calls too.
            self.sql.scalar(
                select(OrganizationRow.id)
                .join(ProjectRow)
                .where(ProjectRow.id == self.project_id)
                .with_for_update(of=OrganizationRow)
            )
        result = self.sql.execute(query).one_or_none()
        if result is None:
            raise NotFoundError("Project not found")
        organization_id, role = result
        if write and role not in {"owner", "admin", "developer"}:
            raise AppError(
                code="forbidden", message="This role cannot modify claims", status_code=403
            )
        return organization_id, role

    def claim(self, claim_id: UUID, *, lock: bool = False) -> ClaimRequestRow:
        query = select(ClaimRequestRow).where(
            ClaimRequestRow.id == claim_id, ClaimRequestRow.project_id == self.project_id
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = self.sql.scalar(query)
        if row is None:
            raise NotFoundError("Claim not found")
        return row

    def form(self, claim_id: UUID, *, lock: bool = False) -> ClaimFormRow:
        query = select(ClaimFormRow).where(
            ClaimFormRow.claim_id == claim_id, ClaimFormRow.project_id == self.project_id
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = self.sql.scalar(query)
        if row is None:
            raise NotFoundError("Claim form not found")
        return row

    def schema(self, schema_id: UUID) -> ClaimSchemaRow:
        row = self.sql.scalar(
            select(ClaimSchemaRow).where(
                ClaimSchemaRow.id == schema_id, ClaimSchemaRow.project_id == self.project_id
            )
        )
        if row is None:
            raise NotFoundError("Claim schema not found")
        return row

    def attempt(self, claim_id: UUID, attempt_id: UUID) -> ClaimSessionRow:
        row = self.sql.scalar(
            select(ClaimSessionRow)
            .where(
                ClaimSessionRow.id == attempt_id,
                ClaimSessionRow.claim_id == claim_id,
                ClaimSessionRow.project_id == self.project_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise NotFoundError("Claim attempt not found")
        return row

    def operation(self, key: str) -> ClaimOperationRow | None:
        return self.sql.scalar(
            select(ClaimOperationRow).where(
                ClaimOperationRow.project_id == self.project_id,
                ClaimOperationRow.request_key == key,
            )
        )
