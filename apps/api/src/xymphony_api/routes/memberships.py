from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow, UserRow
from xymphony_api.schemas import (
    MembershipCreateRequest,
    MembershipResponse,
    MembershipUpdateRequest,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}/memberships",
    tags=["memberships"],
    dependencies=[Depends(require_project_access)],
)


def _organization_id(session: Session, project_id: UUID, *, lock: bool = True) -> UUID:
    organization_id = session.scalar(
        select(ProjectRow.organization_id).where(ProjectRow.id == project_id)
    )
    if organization_id is None:
        raise NotFoundError("Project not found")
    # Every membership mutation takes the same organization lock before counting owners.
    if lock:
        session.execute(
            select(OrganizationRow.id)
            .where(OrganizationRow.id == organization_id)
            .with_for_update()
        )
    return organization_id


def _require_manager(role: str) -> None:
    if role not in {"owner", "admin"}:
        raise AppError(code="forbidden", message="Owner or admin role required", status_code=403)


@router.get("", response_model=list[MembershipResponse])
def list_members(
    project_id: UUID, session: Session = Depends(get_db_session)
) -> list[MembershipResponse]:
    organization_id = _organization_id(session, project_id, lock=False)
    rows = session.execute(
        select(UserRow.id, UserRow.email, MembershipRow.role)
        .join(MembershipRow, MembershipRow.user_id == UserRow.id)
        .where(MembershipRow.organization_id == organization_id)
        .order_by(UserRow.email)
    ).all()
    return [MembershipResponse(user_id=row.id, email=row.email, role=row.role) for row in rows]


@router.post("", response_model=MembershipResponse, status_code=status.HTTP_201_CREATED)
def add_member(
    project_id: UUID,
    body: MembershipCreateRequest,
    role: str = Depends(require_project_access),
    session: Session = Depends(get_db_session),
) -> MembershipResponse:
    _require_manager(role)
    organization_id = _organization_id(session, project_id)
    user = session.scalar(select(UserRow).where(UserRow.email == body.email.strip().lower()))
    if user is None:
        raise NotFoundError("User account not found; the user must register first")
    if session.scalar(
        select(MembershipRow.id).where(
            MembershipRow.organization_id == organization_id, MembershipRow.user_id == user.id
        )
    ):
        raise ConflictError("membership_exists", "User is already a member")
    membership = MembershipRow(organization_id=organization_id, user_id=user.id, role=body.role)
    session.add(membership)
    session.commit()
    return MembershipResponse(user_id=user.id, email=user.email, role=membership.role)


@router.patch("/{user_id}", response_model=MembershipResponse)
def change_role(
    project_id: UUID,
    user_id: UUID,
    body: MembershipUpdateRequest,
    role: str = Depends(require_project_access),
    session: Session = Depends(get_db_session),
) -> MembershipResponse:
    _require_manager(role)
    organization_id = _organization_id(session, project_id)
    member = session.scalar(
        select(MembershipRow).where(
            MembershipRow.organization_id == organization_id, MembershipRow.user_id == user_id
        )
    )
    user = session.get(UserRow, user_id)
    if member is None or user is None:
        raise NotFoundError("Membership not found")
    if member.role == "owner" and body.role != "owner":
        owners = (
            session.scalar(
                select(func.count())
                .select_from(MembershipRow)
                .where(
                    MembershipRow.organization_id == organization_id, MembershipRow.role == "owner"
                )
            )
            or 0
        )
        if owners <= 1:
            raise ConflictError("last_owner", "An organization must retain at least one owner")
    member.role = body.role
    session.commit()
    return MembershipResponse(user_id=user.id, email=user.email, role=member.role)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    project_id: UUID,
    user_id: UUID,
    role: str = Depends(require_project_access),
    session: Session = Depends(get_db_session),
) -> Response:
    _require_manager(role)
    organization_id = _organization_id(session, project_id)
    member = session.scalar(
        select(MembershipRow).where(
            MembershipRow.organization_id == organization_id, MembershipRow.user_id == user_id
        )
    )
    if member is None:
        raise NotFoundError("Membership not found")
    if member.role == "owner":
        owners = (
            session.scalar(
                select(func.count())
                .select_from(MembershipRow)
                .where(
                    MembershipRow.organization_id == organization_id, MembershipRow.role == "owner"
                )
            )
            or 0
        )
        if owners <= 1:
            raise ConflictError("last_owner", "An organization must retain at least one owner")
    session.delete(member)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
