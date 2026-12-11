"""Version-scoped dataset reads shared by API and the registered read-only tool."""

from typing import cast
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.job_models import IndexGenerationRow, VersionIndexGenerationRow
from xymphony_api.knowledge_models import DatasetGenerationRow, DatasetRecordRow
from xymphony_api.models import (
    AgentVersionKnowledgeBaseRow,
    AgentVersionRow,
    DocumentRow,
    KnowledgeBaseRow,
)
from xymphony_api.structured_data import DataType, query_rows
from xymphony_contracts.datasets import DatasetQuery, DatasetResult


def dataset_generation(
    sql: Session, project_id: UUID, version_id: UUID, document_id: UUID
) -> DatasetGenerationRow:
    generation = sql.scalar(
        select(DatasetGenerationRow)
        .join(IndexGenerationRow, IndexGenerationRow.id == DatasetGenerationRow.generation_id)
        .join(DocumentRow, DocumentRow.id == IndexGenerationRow.document_id)
        .join(KnowledgeBaseRow, KnowledgeBaseRow.id == DocumentRow.knowledge_base_id)
        .join(
            AgentVersionKnowledgeBaseRow,
            AgentVersionKnowledgeBaseRow.knowledge_base_id == KnowledgeBaseRow.id,
        )
        .join(AgentVersionRow, AgentVersionRow.id == AgentVersionKnowledgeBaseRow.agent_version_id)
        .join(
            VersionIndexGenerationRow,
            (VersionIndexGenerationRow.agent_version_id == AgentVersionRow.id)
            & (VersionIndexGenerationRow.generation_id == IndexGenerationRow.id),
        )
        .where(
            AgentVersionRow.id == version_id,
            AgentVersionRow.project_id == project_id,
            AgentVersionRow.status == "published",
            DocumentRow.id == document_id,
            KnowledgeBaseRow.project_id == project_id,
            KnowledgeBaseRow.organization_id == AgentVersionRow.organization_id,
        )
    )
    if generation is None:
        raise NotFoundError("Indexed dataset not available to this published version")
    return generation


def execute_query(
    sql: Session, project_id: UUID, version_id: UUID, document_id: UUID, query: DatasetQuery
) -> DatasetResult:
    sql.execute(text("SET LOCAL statement_timeout = '1500ms'"))
    generation = dataset_generation(sql, project_id, version_id, document_id)
    records = list(
        sql.scalars(
            select(DatasetRecordRow)
            .where(DatasetRecordRow.generation_id == generation.generation_id)
            .order_by(DatasetRecordRow.row_number)
            .limit(10001)
        )
    )
    if len(records) > 10000 or len(records) != generation.row_count:
        raise AppError(
            code="dataset_integrity", message="Dataset row count is invalid", status_code=409
        )
    try:
        result = query_rows(
            document_id=document_id,
            generation_id=generation.generation_id,
            schema=cast(dict[str, DataType], generation.schema_types),
            rows=[(r.row_number, cast(dict[str, JsonValue], r.values)) for r in records],
            query=query,
        )
    except ValueError as exc:
        raise AppError(code="invalid_dataset_query", message=str(exc), status_code=422) from exc
    if len(result.model_dump_json().encode()) > 32768:
        raise AppError(
            code="dataset_result_limit",
            message="Use fewer rows/columns; result exceeds 32 KB",
            status_code=422,
        )
    return result
