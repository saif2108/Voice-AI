"""Actor-private, project/agent-scoped memory management with existing RBAC."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.memory_store import MemoryService
from xymphony_contracts.memory import (
    MemoryCorrect,
    MemoryCreate,
    MemoryDetail,
    MemoryList,
    MemoryTransition,
    MemoryView,
)

router = APIRouter(
    prefix="/v1/projects/{project_id}/agents/{agent_id}/memories",
    tags=["memory"],
    dependencies=[Depends(require_project_access)],
)


def service(
    project_id: UUID,
    agent_id: UUID,
    actor_id: UUID = Depends(current_user_id),
    sql: Session = Depends(get_db_session),
) -> MemoryService:
    return MemoryService(sql, project_id, agent_id, actor_id)


@router.post("", response_model=MemoryView, status_code=201)
def create_memory(body: MemoryCreate, store: MemoryService = Depends(service)) -> MemoryView:
    return store.create(body)


@router.get("", response_model=MemoryList)
def list_memories(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    store: MemoryService = Depends(service),
) -> MemoryList:
    items = store.list(limit + 1, offset)
    return MemoryList(
        items=items[:limit], next_offset=offset + limit if len(items) > limit else None
    )


@router.get("/{memory_id}", response_model=MemoryDetail)
def inspect_memory(
    memory_id: UUID,
    revision_offset: int = Query(default=0, ge=0),
    store: MemoryService = Depends(service),
) -> MemoryDetail:
    return store.inspect(memory_id, revision_offset)


@router.patch("/{memory_id}", response_model=MemoryView)
def correct_memory(
    memory_id: UUID, body: MemoryCorrect, store: MemoryService = Depends(service)
) -> MemoryView:
    return store.correct(memory_id, body)


@router.post("/{memory_id}/transition", response_model=MemoryView)
def transition_memory(
    memory_id: UUID, body: MemoryTransition, store: MemoryService = Depends(service)
) -> MemoryView:
    return store.transition(memory_id, body)
