"""Human handoff routes; provider facts cannot be asserted by browser clients."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id
from xymphony_api.deps import get_db_session
from xymphony_api.routes.claims import RequestKey
from xymphony_api.telephony.handoff import HandoffCommand, HandoffContext, Handoffs, HandoffView

router = APIRouter(prefix="/v1/projects/{project_id}", tags=["handoffs"])


def service(
    project_id: UUID, actor: UUID = Depends(current_user_id), sql: Session = Depends(get_db_session)
) -> Handoffs:
    return Handoffs(sql, project_id, actor)


@router.get("/supervision/handoffs", response_model=list[HandoffView])
def queue(
    response: Response,
    state: str | None = Query(None, max_length=16),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
    store: Handoffs = Depends(service),
) -> list[HandoffView]:
    response.headers["Cache-Control"] = "no-store, private"
    return store.queue(state, limit, offset)


@router.get("/supervision/handoffs/{identifier}", response_model=HandoffView)
def detail(identifier: UUID, store: Handoffs = Depends(service)) -> HandoffView:
    return store.view(store.get(identifier))


@router.get("/supervision/handoffs/{identifier}/context", response_model=HandoffContext)
def context(
    identifier: UUID, response: Response, store: Handoffs = Depends(service)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store, private"
    return store.context(identifier)


@router.post("/claims/{claim_id}/call-history/{attempt_id}/handoff", response_model=HandoffView)
def command(
    claim_id: UUID,
    attempt_id: UUID,
    body: HandoffCommand,
    key: RequestKey,
    store: Handoffs = Depends(service),
) -> HandoffView:
    return store.command(claim_id, attempt_id, body, key)
