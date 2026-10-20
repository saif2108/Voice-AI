"""Shared fail-closed row invariant for server-owned call associations."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.errors import ConflictError
from xymphony_api.models import OrganizationRow, ProjectRow


def required[T](value: T | None) -> T:
    if value is None:
        raise ConflictError("call_association_missing", "Call association is unavailable")
    return value


def lock_scope(sql: Session, project_id: UUID) -> None:
    required(
        sql.scalar(
            select(OrganizationRow.id)
            .join(ProjectRow)
            .where(ProjectRow.id == project_id)
            .with_for_update(of=OrganizationRow)
        )
    )
