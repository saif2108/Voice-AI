from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.config import get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.routes.claims import RequestKey
from xymphony_api.telephony.config import TelephonySettings
from xymphony_api.telephony.contracts import CallAction, CallCreate, CallReschedule, CallView
from xymphony_api.telephony.models import CallRequestRow
from xymphony_api.telephony.service import CallService

router = APIRouter(
    prefix="/v1/projects/{project_id}/claims/{claim_id}/calls",
    tags=["claim-calls"],
    dependencies=[Depends(require_project_access)],
)


def service(
    project_id: UUID, actor: UUID = Depends(current_user_id), sql: Session = Depends(get_db_session)
) -> CallService:
    return CallService(sql, project_id, actor, TelephonySettings(), get_settings())


@router.post("", response_model=CallView, status_code=201)
def create(
    claim_id: UUID, body: CallCreate, key: RequestKey, store: CallService = Depends(service)
) -> CallView:
    return store.create(claim_id, body, key)


@router.get("", response_model=list[CallView])
def list_calls(
    claim_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    store: CallService = Depends(service),
) -> list[CallView]:
    store.claims.repo.authorize()
    store.claims.repo.claim(claim_id)
    return [
        store.view(row)
        for row in store.sql.scalars(
            select(CallRequestRow)
            .where(
                CallRequestRow.claim_id == claim_id,
                CallRequestRow.project_id == store.project_id,
            )
            .order_by(CallRequestRow.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    ]


@router.get("/{request_id}", response_model=CallView)
def get(claim_id: UUID, request_id: UUID, store: CallService = Depends(service)) -> CallView:
    return store.view(store.request(claim_id, request_id))


@router.post("/{request_id}/cancel", response_model=CallView)
def cancel(
    claim_id: UUID,
    request_id: UUID,
    body: CallAction,
    key: RequestKey,
    store: CallService = Depends(service),
) -> CallView:
    return store.cancel(claim_id, request_id, body, key)


@router.post("/{request_id}/reschedule", response_model=CallView)
def reschedule(
    claim_id: UUID,
    request_id: UUID,
    body: CallReschedule,
    key: RequestKey,
    store: CallService = Depends(service),
) -> CallView:
    return store.reschedule(claim_id, request_id, body, key)
