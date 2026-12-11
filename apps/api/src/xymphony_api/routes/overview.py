"""Authoritative project totals, independent of list pagination."""

from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import NotFoundError
from xymphony_api.mapping import agent_to_contract
from xymphony_api.models import AgentRow, ConversationMessageRow, ProjectRow, SessionRow
from xymphony_contracts import Agent

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["overview"],
    dependencies=[Depends(require_project_access)],
)


class ProjectOverview(BaseModel):
    total_agents: int
    total_sessions: int
    active_sessions: int
    message_count: int
    recent_agents: list[Agent]


@router.get("/overview", response_model=ProjectOverview)
def project_overview(
    project_id: UUID,
    db: Session = Depends(get_db_session),
) -> ProjectOverview:
    project = db.get(ProjectRow, project_id)
    if project is None:
        raise NotFoundError("Project not found")
    agents = (
        AgentRow.project_id == project_id,
        AgentRow.organization_id == project.organization_id,
    )
    sessions = (
        SessionRow.project_id == project_id,
        SessionRow.organization_id == project.organization_id,
    )
    return ProjectOverview(
        total_agents=db.scalar(select(func.count()).select_from(AgentRow).where(*agents)) or 0,
        total_sessions=db.scalar(select(func.count()).select_from(SessionRow).where(*sessions))
        or 0,
        active_sessions=db.scalar(
            select(func.count())
            .select_from(SessionRow)
            .where(*sessions, SessionRow.status == "active")
        )
        or 0,
        message_count=db.scalar(
            select(func.count())
            .select_from(ConversationMessageRow)
            .join(SessionRow, ConversationMessageRow.session_id == SessionRow.id)
            .where(
                *sessions,
                ConversationMessageRow.organization_id == project.organization_id,
                ConversationMessageRow.status == "committed",
            )
        )
        or 0,
        recent_agents=[
            agent_to_contract(row)
            for row in db.scalars(
                select(AgentRow)
                .where(*agents)
                .order_by(AgentRow.created_at.desc(), AgentRow.id.desc())
                .limit(5)
            )
        ],
    )
