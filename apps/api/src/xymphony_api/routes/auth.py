from uuid import uuid4

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import hash_password, issue_token, verify_password
from xymphony_api.config import Settings, get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, ConflictError
from xymphony_api.ingress import auth_admission
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow, UserRow
from xymphony_api.schemas import AuthResponse, LoginRequest, RegisterRequest

router = APIRouter(prefix="/v1/auth", tags=["auth"], dependencies=[Depends(auth_admission)])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    email = body.email.strip().lower()
    if session.scalar(select(UserRow.id).where(UserRow.email == email)):
        raise ConflictError("email_exists", "An account with this email already exists")
    user = UserRow(email=email, password_hash=hash_password(body.password))
    organization = OrganizationRow(name=body.organization_name.strip(), slug=f"{uuid4().hex[:12]}")
    session.add_all([user, organization])
    session.flush()
    project = ProjectRow(
        organization_id=organization.id, name=body.project_name.strip(), slug="default"
    )
    session.add_all(
        [project, MembershipRow(organization_id=organization.id, user_id=user.id, role="owner")]
    )
    session.commit()
    return AuthResponse(
        access_token=issue_token(user.id, settings),
        user_id=user.id,
        project_id=project.id,
        role="owner",
    )


@router.post("/login", response_model=AuthResponse)
def login(
    body: LoginRequest,
    session: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    user = session.scalar(select(UserRow).where(UserRow.email == body.email.strip().lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise AppError(
            code="invalid_credentials", message="Email or password is incorrect", status_code=401
        )
    membership = session.execute(
        select(MembershipRow, ProjectRow)
        .join(ProjectRow, ProjectRow.organization_id == MembershipRow.organization_id)
        .where(MembershipRow.user_id == user.id)
        .order_by(ProjectRow.created_at)
        .limit(1)
    ).first()
    if membership is None:
        raise AppError(
            code="no_project_access", message="This account has no project access", status_code=403
        )
    member, project = membership
    return AuthResponse(
        access_token=issue_token(user.id, settings),
        user_id=user.id,
        project_id=project.id,
        role=member.role,
    )
