from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session, get_session_service
from xymphony_api.schemas import (
    MessageListResponse,
    SessionCreateRequest,
    SessionListResponse,
    TextMessageRequest,
    TextMessageResponse,
)
from xymphony_api.services import SessionService
from xymphony_api.text_turn import run_text_turn
from xymphony_contracts.session import Session

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["sessions"],
    dependencies=[Depends(require_project_access)],
)


@router.post("/sessions", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    project_id: UUID,
    body: SessionCreateRequest,
    service: SessionService = Depends(get_session_service),
) -> Session:
    return service.create_session(project_id, body)


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(
    project_id: UUID,
    service: SessionService = Depends(get_session_service),
) -> SessionListResponse:
    return SessionListResponse(items=service.list_sessions(project_id))


@router.get("/sessions/{session_id}", response_model=Session)
def get_session(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
) -> Session:
    return service.get_session(project_id, session_id)


@router.get("/sessions/{session_id}/messages", response_model=MessageListResponse)
def list_session_messages(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
) -> MessageListResponse:
    items = service.list_messages(project_id, session_id)
    return MessageListResponse(items=items)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=TextMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def send_session_message(
    project_id: UUID,
    session_id: UUID,
    body: TextMessageRequest,
    sql: SqlSession = Depends(get_db_session),
) -> TextMessageResponse:
    content = await run_text_turn(
        sql,
        project_id=project_id,
        session_id=session_id,
        content=body.content,
    )
    return TextMessageResponse(content=content)
