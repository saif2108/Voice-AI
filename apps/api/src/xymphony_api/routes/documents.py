from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import object_session

from xymphony_api.auth import require_knowledge_base_access
from xymphony_api.deps import get_document_service
from xymphony_api.document_extraction import MAX_UPLOAD_BYTES, extract_document
from xymphony_api.errors import NotFoundError
from xymphony_api.index_jobs import enqueue_index
from xymphony_api.job_models import JobRow
from xymphony_api.models import DocumentChunkRow, DocumentRow
from xymphony_api.schemas import (
    DocumentCreateRequest,
    KnowledgeBaseDocumentListResponse,
    KnowledgeBaseDocumentResponse,
)
from xymphony_api.services import DocumentService

router = APIRouter(
    prefix="/v1/knowledge-bases/{knowledge_base_id}",
    tags=["documents"],
    dependencies=[Depends(require_knowledge_base_access)],
)


def document_response(document: DocumentRow) -> KnowledgeBaseDocumentResponse:
    sql = object_session(document)
    assert sql is not None
    count = (
        sql.scalar(
            select(func.count())
            .select_from(DocumentChunkRow)
            .where(
                DocumentChunkRow.document_id == document.id,
                DocumentChunkRow.generation_id == document.active_generation_id,
                DocumentChunkRow.embedding.is_not(None),
            )
        )
        if document.active_generation_id is not None
        else 0
    )
    job = sql.scalar(
        select(JobRow)
        .where(
            JobRow.kind == "document_index",
            JobRow.payload["document_id"].astext == str(document.id),
        )
        .order_by(JobRow.created_at.desc())
        .limit(1)
    )
    return KnowledgeBaseDocumentResponse(
        id=document.id,
        name=document.name,
        created_at=document.created_at,
        indexed=bool(count),
        chunk_count=int(count or 0),
        indexing_status=job.status if job is not None else ("completed" if count else "failed"),
        job_id=job.id if job else None,
        active_generation_id=document.active_generation_id,
    )


@router.post(
    "/documents/upload",
    response_model=KnowledgeBaseDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    knowledge_base_id: UUID,
    file: UploadFile,
    service: DocumentService = Depends(get_document_service),
) -> KnowledgeBaseDocumentResponse:
    try:
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        filename = (file.filename or "document").replace("\\", "/").rsplit("/", 1)[-1]
        content = extract_document(filename, data)
        document = service.create_document(
            knowledge_base_id, DocumentCreateRequest(name=filename, content=content)
        )
        return document_response(document)
    finally:
        file.file.close()


@router.post(
    "/documents",
    response_model=KnowledgeBaseDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_document(
    knowledge_base_id: UUID,
    body: DocumentCreateRequest,
    service: DocumentService = Depends(get_document_service),
) -> KnowledgeBaseDocumentResponse:
    document = service.create_document(
        knowledge_base_id=knowledge_base_id,
        body=body,
    )

    return document_response(document)


@router.post(
    "/documents/{document_id}/reindex",
    response_model=KnowledgeBaseDocumentResponse,
    status_code=202,
)
def reindex_document(
    knowledge_base_id: UUID,
    document_id: UUID,
    service: DocumentService = Depends(get_document_service),
) -> KnowledgeBaseDocumentResponse:
    knowledge = service.require_knowledge_base(knowledge_base_id)
    sql = object_session(knowledge)
    assert sql is not None
    document = sql.get(DocumentRow, document_id)
    if document is None or document.knowledge_base_id != knowledge_base_id:
        raise NotFoundError("Document not found")
    enqueue_index(sql, document)
    return document_response(document)


@router.get(
    "/documents",
    response_model=KnowledgeBaseDocumentListResponse,
)
def list_documents(
    knowledge_base_id: UUID,
    service: DocumentService = Depends(get_document_service),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
) -> KnowledgeBaseDocumentListResponse:
    knowledge = service.require_knowledge_base(knowledge_base_id)
    sql = object_session(knowledge)
    assert sql is not None
    documents = list(
        sql.scalars(
            select(DocumentRow)
            .where(DocumentRow.knowledge_base_id == knowledge_base_id)
            .order_by(DocumentRow.created_at.desc(), DocumentRow.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    more = len(documents) > limit
    documents = documents[:limit]
    ids = [document.id for document in documents]
    generations = [
        document.active_generation_id for document in documents if document.active_generation_id
    ]
    counts: dict[UUID | None, int] = (
        {
            generation: count
            for generation, count in sql.execute(
                select(DocumentChunkRow.generation_id, func.count())
                .where(
                    DocumentChunkRow.generation_id.in_(generations),
                    DocumentChunkRow.embedding.is_not(None),
                )
                .group_by(DocumentChunkRow.generation_id)
            ).all()
        }
        if generations
        else {}
    )
    document_reference = JobRow.payload["document_id"].astext
    jobs = (
        list(
            sql.scalars(
                select(JobRow)
                .where(
                    JobRow.kind == "document_index", document_reference.in_([str(i) for i in ids])
                )
                .distinct(document_reference)
                .order_by(document_reference, JobRow.created_at.desc(), JobRow.id.desc())
            )
        )
        if ids
        else []
    )
    latest = {job.payload["document_id"]: job for job in jobs}
    items = []
    for document in documents:
        count = int(counts.get(document.active_generation_id, 0))
        job = latest.get(str(document.id))
        items.append(
            KnowledgeBaseDocumentResponse(
                id=document.id,
                name=document.name,
                created_at=document.created_at,
                indexed=bool(count),
                chunk_count=count,
                indexing_status=job.status if job else ("completed" if count else "failed"),
                job_id=job.id if job else None,
                active_generation_id=document.active_generation_id,
            )
        )
    return KnowledgeBaseDocumentListResponse(
        items=items, next_offset=offset + limit if more else None
    )
