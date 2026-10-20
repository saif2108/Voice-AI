"""Staff-only link management and authenticated metadata streaming."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import AccessGrantRow
from xymphony_api.claims.events import watermark
from xymphony_api.claims.notification_models import NotificationRow
from xymphony_api.claims.notifications import (
    LinkRequest,
    NotificationService,
    Revoke,
    grant_view,
    notification_view,
)
from xymphony_api.claims.streams import reserve, stream
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.routes.claims import RequestKey
from xymphony_api.telephony.repository import lock_scope

router = APIRouter(
    prefix="/v1/projects/{project_id}/claims/{claim_id}",
    tags=["claim-access"],
    dependencies=[Depends(require_project_access)],
)
events_router = APIRouter(tags=["claim-access"])


def store(
    project_id: UUID, actor: UUID = Depends(current_user_id), sql: Session = Depends(get_db_session)
) -> NotificationService:
    return NotificationService(sql, project_id, actor)


@router.get("/live-snapshot")
def snapshot(claim_id: UUID, service: NotificationService = Depends(store)) -> dict[str, Any]:
    lock_scope(service.sql, service.claims.repo.project_id)
    _, role = service.claims.repo.authorize()
    result = service.claims.get(claim_id).model_dump(mode="json")
    terminal = result["claim"]["status"] in {"completed", "cancelled"}
    return {
        **result,
        "watermark": watermark(service.sql, claim_id),
        "permissions": {
            "can_edit": role != "viewer" and not terminal,
            "can_attest": role in {"owner", "admin"} and not terminal,
            "read_only_reason": "This claim or role is read-only"
            if role == "viewer" or terminal
            else None,
        },
    }


@router.post("/access-links", status_code=201)
def create(
    claim_id: UUID,
    body: LinkRequest,
    key: RequestKey,
    service: NotificationService = Depends(store),
) -> dict[str, Any]:
    return service.create(claim_id, body, key)


@router.get("/access-links")
def grants(claim_id: UUID, service: NotificationService = Depends(store)) -> list[dict[str, Any]]:
    service.claims.get(claim_id)
    return [
        grant_view(row)
        for row in service.sql.scalars(
            select(AccessGrantRow)
            .where(
                AccessGrantRow.project_id == service.claims.repo.project_id,
                AccessGrantRow.claim_id == claim_id,
            )
            .order_by(AccessGrantRow.created_at.desc())
            .limit(100)
        )
    ]


@router.post("/access-links/{grant_id}/revoke")
def revoke(
    claim_id: UUID,
    grant_id: UUID,
    body: Revoke,
    key: RequestKey,
    service: NotificationService = Depends(store),
) -> dict[str, Any]:
    return service.revoke(claim_id, grant_id, body, key)


@router.post("/access-links/{grant_id}/resend", status_code=201)
def resend(
    claim_id: UUID,
    grant_id: UUID,
    body: LinkRequest,
    key: RequestKey,
    service: NotificationService = Depends(store),
) -> dict[str, Any]:
    return service.create(claim_id, body, key, grant_id)


@router.get("/notifications")
def notifications(
    claim_id: UUID, service: NotificationService = Depends(store)
) -> list[dict[str, Any]]:
    service.claims.get(claim_id)
    return [
        notification_view(row)
        for row in service.sql.scalars(
            select(NotificationRow)
            .where(
                NotificationRow.project_id == service.claims.repo.project_id,
                NotificationRow.claim_id == claim_id,
            )
            .order_by(NotificationRow.created_at.desc())
            .limit(100)
        )
    ]


@router.get("/notifications/{notification_id}")
def notification(
    claim_id: UUID, notification_id: UUID, service: NotificationService = Depends(store)
) -> dict[str, Any]:
    service.claims.get(claim_id)
    row = service.sql.get(NotificationRow, notification_id)
    if row is None or row.project_id != service.claims.repo.project_id or row.claim_id != claim_id:
        raise NotFoundError("Notification not found")
    return notification_view(row)


@events_router.get("/v1/projects/{project_id}/claims/{claim_id}/events")
def events(
    project_id: UUID,
    claim_id: UUID,
    request: Request,
    after: int = 0,
    actor: UUID = Depends(current_user_id),
) -> StreamingResponse:
    raw = request.headers.get("last-event-id", str(after))
    if not raw.isdecimal() or len(raw) > 16:
        raise AppError(code="claim_cursor_invalid", message="Invalid cursor", status_code=422)
    settings, factory = AccessSettings(), get_session_factory(get_settings())
    connection = reserve(factory, settings, claim_id, project_id, actor, None)
    return StreamingResponse(
        stream(factory, settings, connection, claim_id, project_id, int(raw), actor_id=actor),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
