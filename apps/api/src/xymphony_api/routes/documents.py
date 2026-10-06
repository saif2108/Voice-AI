from uuid import UUID

from fastapi import APIRouter, Depends, UploadFile, status

from xymphony_api.auth import require_knowledge_base_access
from xymphony_api.deps import get_document_service
from xymphony_api.document_extraction import MAX_UPLOAD_BYTES, extract_document
from xymphony_api.models import DocumentRow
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
    chunks = document.chunks
    return KnowledgeBaseDocumentResponse(
        id=document.id,
        name=document.name,
        created_at=document.created_at,
        indexed=bool(chunks) and all(chunk.embedding is not None for chunk in chunks),
        chunk_count=len(chunks),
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


@router.get(
    "/documents",
    response_model=KnowledgeBaseDocumentListResponse,
)
def list_documents(
    knowledge_base_id: UUID,
    service: DocumentService = Depends(get_document_service),
) -> KnowledgeBaseDocumentListResponse:
    documents = service.list_documents(
        knowledge_base_id=knowledge_base_id,
    )

    return KnowledgeBaseDocumentListResponse(
        items=[document_response(document) for document in documents],
    )
