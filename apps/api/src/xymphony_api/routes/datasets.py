from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.datasets import dataset_generation, execute_query
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.job_models import IndexGenerationRow, VersionIndexGenerationRow
from xymphony_api.knowledge_models import DatasetGenerationRow
from xymphony_api.models import AgentVersionRow, DocumentRow, KnowledgeBaseRow
from xymphony_contracts.datasets import DatasetQuery, DatasetResult

router = APIRouter(
    prefix="/v1/projects/{project_id}/agent-versions/{version_id}/datasets",
    tags=["datasets"],
    dependencies=[Depends(require_project_access)],
)


@router.get("")
def list_datasets(
    project_id: UUID,
    version_id: UUID,
    sql: Session = Depends(get_db_session),
    offset: int = Query(0, ge=0),
) -> dict[str, object]:
    if (
        sql.scalar(
            select(AgentVersionRow.id).where(
                AgentVersionRow.id == version_id,
                AgentVersionRow.project_id == project_id,
                AgentVersionRow.status == "published",
            )
        )
        is None
    ):
        raise NotFoundError("Published version not found")
    rows = sql.execute(
        select(DocumentRow, DatasetGenerationRow)
        .join(KnowledgeBaseRow, KnowledgeBaseRow.id == DocumentRow.knowledge_base_id)
        .join(IndexGenerationRow, IndexGenerationRow.document_id == DocumentRow.id)
        .join(DatasetGenerationRow, DatasetGenerationRow.generation_id == IndexGenerationRow.id)
        .join(
            VersionIndexGenerationRow,
            VersionIndexGenerationRow.generation_id == IndexGenerationRow.id,
        )
        .where(
            KnowledgeBaseRow.project_id == project_id,
            VersionIndexGenerationRow.agent_version_id == version_id,
        )
        .order_by(DocumentRow.created_at.desc(), DocumentRow.id.desc())
        .offset(offset)
        .limit(21)
    ).all()
    result = []
    for document, dataset in rows[:20]:
        dataset_generation(sql, project_id, version_id, document.id)
        result.append(
            {
                "document_id": document.id,
                "name": document.name,
                "generation_id": dataset.generation_id,
                "schema_types": dataset.schema_types,
                "row_count": dataset.row_count,
            }
        )
    return {"items": result, "next_offset": offset + 20 if len(rows) > 20 else None}


@router.get("/{document_id}/query", response_model=DatasetResult)
def read_query(
    project_id: UUID,
    version_id: UUID,
    document_id: UUID,
    query_json: str = Query(max_length=8192),
    sql: Session = Depends(get_db_session),
) -> DatasetResult:
    try:
        parsed = DatasetQuery.model_validate_json(query_json)
    except ValidationError as exc:
        raise AppError(
            code="invalid_dataset_query",
            message="Query does not match the typed schema",
            status_code=422,
        ) from exc
    return execute_query(sql, project_id, version_id, document_id, parsed)


@router.post("/{document_id}/query", response_model=DatasetResult)
def query_dataset(
    project_id: UUID,
    version_id: UUID,
    document_id: UUID,
    body: DatasetQuery,
    sql: Session = Depends(get_db_session),
) -> DatasetResult:
    return execute_query(sql, project_id, version_id, document_id, body)
