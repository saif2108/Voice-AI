from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.claims.call_history import authorize_runtime_call_content
from xymphony_api.config import Settings, get_settings
from xymphony_api.deps import get_db_session, get_session_service
from xymphony_api.errors import AppError
from xymphony_api.models import ContextSnapshotRow, WorkflowRunRow
from xymphony_api.schemas import (
    LiveKitTokenResponse,
    MessageListResponse,
    SessionCreateRequest,
    SessionListResponse,
    TextMessageRequest,
    TextMessageResponse,
)
from xymphony_api.services import SessionService
from xymphony_api.text_turn import run_text_turn
from xymphony_api.voice_policy import VoicePolicy, browser_identity
from xymphony_api.workflow_store import run_contract
from xymphony_contracts.intelligence import ContextManifest
from xymphony_contracts.session import Session
from xymphony_contracts.workflow import WorkflowRun
from xymphony_realtime.livekit_token import LiveKitCredentials, mint_participant_token

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["sessions"],
    dependencies=[Depends(require_project_access)],
)


class WorkflowRunListResponse(BaseModel):
    items: list[WorkflowRun]


class ContextSnapshotView(BaseModel):
    model_request_id: UUID
    turn_id: UUID
    agent_version_id: UUID
    manifest: ContextManifest


class ContextSnapshotList(BaseModel):
    items: list[ContextSnapshotView]
    next_offset: int | None = None


class VoiceConnectionRequest(BaseModel):
    connection_id: UUID


class VoiceStopRequest(BaseModel):
    room_name: str


@router.post("/sessions/{session_id}/voice-stop", response_model=Session)
def stop_voice_connection(
    project_id: UUID,
    session_id: UUID,
    body: VoiceStopRequest,
    service: SessionService = Depends(get_session_service),
) -> Session:
    return service.stop_session(project_id, session_id, expected_room=body.room_name)


@router.get("/sessions/{session_id}/context", response_model=ContextSnapshotList)
def inspect_context(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
    sql: SqlSession = Depends(get_db_session),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    actor: UUID = Depends(current_user_id),
) -> ContextSnapshotList:
    authorize_runtime_call_content(sql, project_id, session_id, actor)
    session = service.get_session(project_id, session_id)
    rows = list(
        sql.scalars(
            select(ContextSnapshotRow)
            .where(
                ContextSnapshotRow.project_id == project_id,
                ContextSnapshotRow.organization_id == session.organization_id,
                ContextSnapshotRow.session_id == session_id,
            )
            .order_by(ContextSnapshotRow.created_at.desc(), ContextSnapshotRow.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    return ContextSnapshotList(
        items=[
            ContextSnapshotView(
                model_request_id=row.id,
                turn_id=row.turn_id,
                agent_version_id=row.agent_version_id,
                manifest=ContextManifest.model_validate(row.manifest),
            )
            for row in rows[:limit]
        ],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("/sessions", response_model=Session, status_code=status.HTTP_201_CREATED)
def create_session(
    project_id: UUID,
    body: SessionCreateRequest,
    service: SessionService = Depends(get_session_service),
    user_id: UUID = Depends(current_user_id),
) -> Session:
    if body.livekit_room is not None:
        raise AppError(
            code="room_server_owned", message="Voice rooms are server assigned", status_code=422
        )
    return service.create_session(project_id, body, created_by=user_id)


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(
    project_id: UUID,
    service: SessionService = Depends(get_session_service),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SessionListResponse:
    rows = service.list_sessions(project_id, limit=limit + 1, offset=offset)
    return SessionListResponse(
        items=rows[:limit], next_offset=offset + limit if len(rows) > limit else None
    )


@router.get("/sessions/{session_id}", response_model=Session)
def get_session(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
) -> Session:
    return service.get_session(project_id, session_id)


@router.post("/sessions/{session_id}/stop", response_model=Session)
def stop_session(
    project_id: UUID, session_id: UUID, service: SessionService = Depends(get_session_service)
) -> Session:
    return service.stop_session(project_id, session_id)


@router.post("/sessions/{session_id}/resume", response_model=Session)
def resume_session(
    project_id: UUID, session_id: UUID, service: SessionService = Depends(get_session_service)
) -> Session:
    return service.resume_session(project_id, session_id)


@router.post("/sessions/{session_id}/complete", response_model=Session)
def complete_session(
    project_id: UUID, session_id: UUID, service: SessionService = Depends(get_session_service)
) -> Session:
    return service.complete_session(project_id, session_id)


@router.post("/sessions/{session_id}/voice-token", response_model=LiveKitTokenResponse)
def start_session_voice(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
    settings: Settings = Depends(get_settings),
    body: VoiceConnectionRequest | None = None,
) -> LiveKitTokenResponse:
    if not VoicePolicy(settings.voice_enabled, settings.livekit_configured).allowed:
        raise AppError(
            code="livekit_not_configured",
            message=(
                "Browser voice is disabled by the server safety profile."
                if not settings.voice_enabled
                else "LiveKit is not configured on the server"
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details={
                "stage": "voice_admission",
                "failure_category": "disabled"
                if not settings.voice_enabled
                else "transport_not_configured",
            },
        )
    room = (
        service.prepare_voice_session(project_id, session_id, connection_id=body.connection_id)
        if body is not None
        else service.prepare_voice_session(project_id, session_id)
    )
    participant = mint_participant_token(
        LiveKitCredentials(
            url=settings.livekit_public_url or settings.livekit_url,  # type: ignore[arg-type]
            api_key=settings.livekit_api_key,  # type: ignore[arg-type]
            api_secret=settings.livekit_api_secret,  # type: ignore[arg-type]
        ),
        room_name=room,
        identity=browser_identity(room) or f"browser-{uuid4().hex}",
        ttl_seconds=600,
        # The room-scoped browser sends nonce/generation-bound playback observations.
        # Worker transport accepts only that protocol, not client runtime/claim events.
        can_publish_data=True,
        can_publish_sources=["microphone"],
    )
    return LiveKitTokenResponse(
        url=participant.url,
        room_name=participant.room_name,
        identity=participant.identity,
        token=participant.token,
    )


@router.get("/sessions/{session_id}/messages", response_model=MessageListResponse)
def list_session_messages(
    project_id: UUID,
    session_id: UUID,
    service: SessionService = Depends(get_session_service),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    sql: SqlSession = Depends(get_db_session),
    actor: UUID = Depends(current_user_id),
) -> MessageListResponse:
    authorize_runtime_call_content(sql, project_id, session_id, actor)
    items = service.list_messages(project_id, session_id, limit=limit + 1, offset=offset)
    return MessageListResponse(
        items=items[:limit], next_offset=offset + limit if len(items) > limit else None
    )


@router.get("/sessions/{session_id}/workflow-runs", response_model=WorkflowRunListResponse)
def list_session_workflow_runs(
    project_id: UUID,
    session_id: UUID,
    sql: SqlSession = Depends(get_db_session),
    actor: UUID = Depends(current_user_id),
) -> WorkflowRunListResponse:
    authorize_runtime_call_content(sql, project_id, session_id, actor)
    session = SessionService(sql).get_session(project_id, session_id)
    rows = sql.scalars(
        select(WorkflowRunRow)
        .where(
            WorkflowRunRow.session_id == session.id,
            WorkflowRunRow.project_id == project_id,
            WorkflowRunRow.organization_id == session.organization_id,
        )
        .order_by(WorkflowRunRow.created_at.desc())
        .limit(100)
    ).all()
    return WorkflowRunListResponse(items=[run_contract(row) for row in rows])


@router.post(
    "/sessions/{session_id}/messages",
    response_model=TextMessageResponse,
    status_code=status.HTTP_200_OK,
)
async def send_session_message(
    request: Request,
    project_id: UUID,
    session_id: UUID,
    body: TextMessageRequest,
    sql: SqlSession = Depends(get_db_session),
    actor: UUID = Depends(current_user_id),
) -> TextMessageResponse:
    authorize_runtime_call_content(sql, project_id, session_id, actor)
    content = await run_text_turn(
        sql,
        project_id=project_id,
        session_id=session_id,
        content=body.content,
        trace_id=request.state.trace_id,
        request_id=request.state.request_id,
        idempotency_key=request.headers.get("idempotency-key"),
    )
    return TextMessageResponse(content=content)
