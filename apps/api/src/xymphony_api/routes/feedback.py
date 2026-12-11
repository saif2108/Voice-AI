from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import NotFoundError
from xymphony_api.feedback_models import FeedbackRow
from xymphony_api.models import ConversationMessageRow, SessionRow
from xymphony_contracts.feedback import FeedbackInput, FeedbackRecord

router = APIRouter(
    prefix="/v1/projects/{project_id}/sessions/{session_id}",
    tags=["feedback"],
    dependencies=[Depends(require_project_access)],
)


def scoped_session(sql: Session, project_id: UUID, session_id: UUID) -> SessionRow:
    row = sql.scalar(
        select(SessionRow).where(SessionRow.id == session_id, SessionRow.project_id == project_id)
    )
    if row is None:
        raise NotFoundError("Session not found")
    return row


@router.get("/feedback")
def list_feedback(
    project_id: UUID,
    session_id: UUID,
    sql: Session = Depends(get_db_session),
    offset: int = Query(0, ge=0),
) -> dict[str, object]:
    scoped_session(sql, project_id, session_id)
    rows = list(
        sql.scalars(
            select(FeedbackRow)
            .where(FeedbackRow.project_id == project_id, FeedbackRow.session_id == session_id)
            .order_by(FeedbackRow.created_at.desc(), FeedbackRow.id.desc())
            .offset(offset)
            .limit(21)
        )
    )
    return {
        "items": [FeedbackRecord.model_validate(r) for r in rows[:20]],
        "next_offset": offset + 20 if len(rows) > 20 else None,
    }


@router.post("/messages/{message_id}/feedback", response_model=FeedbackRecord)
def save_feedback(
    project_id: UUID,
    session_id: UUID,
    message_id: UUID,
    body: FeedbackInput,
    sql: Session = Depends(get_db_session),
    actor: UUID = Depends(current_user_id),
) -> FeedbackRecord:
    session = scoped_session(sql, project_id, session_id)
    message = sql.scalar(
        select(ConversationMessageRow).where(
            ConversationMessageRow.id == message_id,
            ConversationMessageRow.session_id == session_id,
            ConversationMessageRow.organization_id == session.organization_id,
            ConversationMessageRow.role == "assistant",
            ConversationMessageRow.status == "committed",
        )
    )
    if message is None:
        raise NotFoundError("Committed assistant response not found")
    # Lock the response to serialize create/update and authorization for this actor.
    sql.refresh(message, with_for_update=True)
    row = sql.scalar(
        select(FeedbackRow).where(
            FeedbackRow.message_id == message_id, FeedbackRow.actor_id == actor
        )
    )
    if row is None:
        row = FeedbackRow(
            organization_id=session.organization_id,
            project_id=project_id,
            session_id=session_id,
            agent_id=session.agent_id,
            agent_version_id=session.agent_version_id,
            message_id=message_id,
            turn_id=message.turn_id,
            actor_id=actor,
        )
        sql.add(row)
    row.rating, row.reason = body.rating, body.reason
    sql.flush()
    return FeedbackRecord.model_validate(row)
