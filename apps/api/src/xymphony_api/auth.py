from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError
from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.config import Settings, get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.models import KnowledgeBaseRow, MembershipRow, ProjectRow

_password_hasher = PasswordHasher()
ROLES = {"owner", "admin", "developer", "viewer"}


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _password_hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError):
        return False


def issue_token(user_id: UUID, settings: Settings) -> str:
    if not settings.auth_jwt_secret:
        raise AppError(
            code="auth_not_configured", message="Authentication is not configured", status_code=503
        )
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(hours=12)},
        settings.auth_jwt_secret,
        algorithm="HS256",
    )


def current_user_id(request: Request, settings: Settings = Depends(get_settings)) -> UUID:
    if not settings.auth_jwt_secret:
        raise AppError(
            code="auth_not_configured", message="Authentication is not configured", status_code=503
        )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise AppError(code="unauthorized", message="Authentication required", status_code=401)
    try:
        claims = jwt.decode(token, settings.auth_jwt_secret, algorithms=["HS256"])
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise AppError(
            code="unauthorized", message="Invalid or expired access token", status_code=401
        ) from exc


def require_project_access(
    request: Request,
    project_id: UUID,
    user_id: UUID = Depends(current_user_id),
    session: Session = Depends(get_db_session),
) -> str:
    row = session.execute(
        select(MembershipRow.role)
        .join(ProjectRow, ProjectRow.organization_id == MembershipRow.organization_id)
        .where(ProjectRow.id == project_id, MembershipRow.user_id == user_id)
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Project not found")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and row == "viewer":
        raise AppError(
            code="forbidden", message="This role cannot modify project resources", status_code=403
        )
    return row


def require_knowledge_base_access(
    request: Request,
    knowledge_base_id: UUID,
    user_id: UUID = Depends(current_user_id),
    session: Session = Depends(get_db_session),
) -> str:
    row = session.execute(
        select(MembershipRow.role)
        .join(ProjectRow, ProjectRow.organization_id == MembershipRow.organization_id)
        .join(KnowledgeBaseRow, KnowledgeBaseRow.project_id == ProjectRow.id)
        .where(KnowledgeBaseRow.id == knowledge_base_id, MembershipRow.user_id == user_id)
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Knowledge base not found")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and row == "viewer":
        raise AppError(
            code="forbidden", message="This role cannot modify project resources", status_code=403
        )
    return row
