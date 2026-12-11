"""Index extracted text outside transactions and publish a complete generation."""

from hashlib import sha256
from pathlib import PurePath
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.job_models import IndexGenerationRow, JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import DocumentChunkRow, DocumentRow, KnowledgeBaseRow, ProjectRow
from xymphony_rag.chunking import chunk_text
from xymphony_rag.embeddings import DEFAULT_MODEL


def enqueue_index(sql: Session, document: DocumentRow) -> JobRow:
    knowledge = sql.get(KnowledgeBaseRow, document.knowledge_base_id)
    if knowledge is None:
        raise NotFoundError("Knowledge base not found")
    sql.execute(
        select(ProjectRow.id).where(ProjectRow.id == knowledge.project_id).with_for_update()
    )
    sql.refresh(document, with_for_update=True)
    existing = sql.scalar(
        select(IndexGenerationRow).where(
            IndexGenerationRow.document_id == document.id, IndexGenerationRow.status == "building"
        )
    )
    if existing is not None:
        job = sql.scalar(
            select(JobRow).where(
                JobRow.kind == "document_index",
                JobRow.payload["generation_id"].astext == str(existing.id),
                JobRow.status.in_(["queued", "running"]),
            )
        )
        if job is not None:
            return job
    from xymphony_api.config import get_settings

    pending = sql.scalar(
        select(func.count())
        .select_from(JobRow)
        .where(JobRow.project_id == knowledge.project_id, JobRow.status.in_(["queued", "running"]))
    )
    if int(pending or 0) >= get_settings().project_job_limit:
        raise AppError(
            code="job_capacity_exceeded", message="Project job capacity reached", status_code=429
        )
    if not chunk_text(document.content):
        raise AppError(
            code="document_empty", message="Document must contain readable text", status_code=422
        )
    generation = IndexGenerationRow(
        document_id=document.id,
        model=DEFAULT_MODEL + "@" + get_settings().embedding_revision,
        content_hash=sha256(document.content.encode()).hexdigest(),
        status="building",
        chunk_count=0,
    )
    sql.add(generation)
    sql.flush()
    job = JobRow(
        organization_id=knowledge.organization_id,
        project_id=knowledge.project_id,
        kind="document_index",
        payload={"document_id": str(document.id), "generation_id": str(generation.id)},
    )
    sql.add(job)
    sql.flush()
    return job


def execute_index(factory: sessionmaker[Session], job: JobRow) -> None:
    generation_id = UUID(job.payload["generation_id"])
    document_id = UUID(job.payload["document_id"])
    with factory() as sql:
        JobLedger.assert_owner(sql, job)
        generation = sql.get(IndexGenerationRow, generation_id)
        document = sql.get(DocumentRow, document_id)
        if generation is None or document is None:
            raise NotFoundError("Document removed before indexing")
        if generation.status == "ready":
            return
        knowledge = sql.get(KnowledgeBaseRow, document.knowledge_base_id)
        if (
            knowledge is None
            or knowledge.project_id != job.project_id
            or knowledge.organization_id != job.organization_id
        ):
            raise NotFoundError("Document is outside the job project")
        content = document.content
        extension = PurePath(document.name).suffix.lower()
    dataset = None
    if extension in {".csv", ".json"}:
        from xymphony_api.structured_data import parse_dataset

        dataset = parse_dataset(content, extension)
    chunks = chunk_text(content)
    from xymphony_api.text_turn import _embedding_provider

    embeddings = _embedding_provider().embed_many(chunks)
    if (
        not chunks
        or len(embeddings) != len(chunks)
        or any(len(value) != 384 for value in embeddings)
    ):
        raise ValueError("invalid embedding dimensions or empty content")
    with factory.begin() as sql:
        owned_job = JobLedger.assert_owner(sql, job)
        sql.execute(select(ProjectRow.id).where(ProjectRow.id == job.project_id).with_for_update())
        document = sql.get(DocumentRow, document_id, with_for_update=True)
        generation = sql.get(IndexGenerationRow, generation_id, with_for_update=True)
        if document is None or generation is None:
            raise NotFoundError("Document removed during indexing")
        if generation.content_hash != sha256(document.content.encode()).hexdigest():
            raise ValueError("document changed during indexing")
        if dataset is not None:
            from xymphony_api.knowledge_models import DatasetGenerationRow, DatasetRecordRow

            schema, rows = dataset
            sql.execute(
                delete(DatasetGenerationRow).where(
                    DatasetGenerationRow.generation_id == generation_id
                )
            )
            sql.add(
                DatasetGenerationRow(
                    generation_id=generation_id, schema_types=schema, row_count=len(rows)
                )
            )
            sql.flush()
            sql.add_all(
                [
                    DatasetRecordRow(generation_id=generation_id, row_number=i, values=row)
                    for i, row in enumerate(rows, 1)
                ]
            )
        sql.execute(delete(DocumentChunkRow).where(DocumentChunkRow.generation_id == generation_id))
        sql.add_all(
            [
                DocumentChunkRow(
                    document_id=document_id,
                    generation_id=generation_id,
                    chunk_index=index,
                    content=text,
                    embedding=embedding,
                    search_vector=func.to_tsvector("english", text),
                )
                for index, (text, embedding) in enumerate(zip(chunks, embeddings, strict=True))
            ]
        )
        if document.active_generation_id is not None:
            previous = sql.get(IndexGenerationRow, document.active_generation_id)
            if previous is not None:
                previous.status = "superseded"
        generation.status = "ready"
        generation.chunk_count = len(chunks)
        document.active_generation_id = generation_id
        owned_job.status = "completed"
        owned_job.finished_at = sql.execute(select(func.clock_timestamp())).scalar_one()
