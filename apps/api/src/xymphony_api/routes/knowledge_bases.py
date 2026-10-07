from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_knowledge_base_service
from xymphony_api.models import KnowledgeBaseRow
from xymphony_api.schemas import (
    AgentVersionKnowledgeBaseAttachRequest,
    AgentVersionKnowledgeBaseListResponse,
    KnowledgeBaseCreateRequest,
    KnowledgeBaseListResponse,
    KnowledgeBaseResponse,
)
from xymphony_api.services import KnowledgeBaseService

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["knowledge-bases"],
    dependencies=[Depends(require_project_access)],
)


def _response(row: KnowledgeBaseRow) -> KnowledgeBaseResponse:
    return KnowledgeBaseResponse(
        id=row.id,
        project_id=row.project_id,
        name=row.name,
        description=row.description,
        created_at=row.created_at,
    )


@router.post("/knowledge-bases", response_model=KnowledgeBaseResponse, status_code=201)
def create_knowledge_base(
    project_id: UUID,
    body: KnowledgeBaseCreateRequest,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> KnowledgeBaseResponse:
    return _response(service.create_knowledge_base(project_id, body))


@router.get("/knowledge-bases", response_model=KnowledgeBaseListResponse)
def list_knowledge_bases(
    project_id: UUID,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> KnowledgeBaseListResponse:
    rows = service.list_knowledge_bases(project_id, limit=limit + 1, offset=offset)
    return KnowledgeBaseListResponse(
        items=[_response(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.delete("/knowledge-bases/{knowledge_base_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_knowledge_base(
    project_id: UUID,
    knowledge_base_id: UUID,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> Response:
    service.delete_knowledge_base(project_id, knowledge_base_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/agents/{agent_id}/versions/{version_id}/knowledge-bases",
    response_model=AgentVersionKnowledgeBaseListResponse,
)
def list_version_knowledge_bases(
    project_id: UUID,
    agent_id: UUID,
    version_id: UUID,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> AgentVersionKnowledgeBaseListResponse:
    rows = service.list_version_knowledge_bases(project_id, agent_id, version_id)
    return AgentVersionKnowledgeBaseListResponse(items=[_response(row) for row in rows])


@router.post(
    "/agents/{agent_id}/versions/{version_id}/knowledge-bases",
    response_model=KnowledgeBaseResponse,
    status_code=status.HTTP_201_CREATED,
)
def attach_version_knowledge_base(
    project_id: UUID,
    agent_id: UUID,
    version_id: UUID,
    body: AgentVersionKnowledgeBaseAttachRequest,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> KnowledgeBaseResponse:
    row = service.attach_to_version(project_id, agent_id, version_id, body.knowledge_base_id)
    return _response(row)


@router.delete(
    "/agents/{agent_id}/versions/{version_id}/knowledge-bases/{knowledge_base_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def detach_version_knowledge_base(
    project_id: UUID,
    agent_id: UUID,
    version_id: UUID,
    knowledge_base_id: UUID,
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> Response:
    service.detach_from_version(project_id, agent_id, version_id, knowledge_base_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
