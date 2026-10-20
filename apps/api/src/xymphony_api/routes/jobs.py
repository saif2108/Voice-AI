"""Project-scoped job status and deliberate cancellation/retry."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.config import get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.job_models import IndexGenerationRow, JobRow
from xymphony_api.jobs import terminal_effect
from xymphony_api.models import ProjectRow

router = APIRouter(
    prefix="/v1/projects/{project_id}/jobs",
    tags=["jobs"],
    dependencies=[Depends(require_project_access)],
)


class JobView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    status: str
    attempt: int
    max_attempts: int
    created_at: datetime
    available_at: datetime
    finished_at: datetime | None
    error_category: str | None


def scoped(sql: Session, project_id: UUID, job_id: UUID, *, lock: bool = False) -> JobRow:
    query = select(JobRow).where(JobRow.id == job_id, JobRow.project_id == project_id)
    if lock:
        query = query.with_for_update()
    row = sql.scalar(query)
    if row is None:
        raise NotFoundError("Job not found")
    return row


@router.get("/{job_id}", response_model=JobView)
def get_job(project_id: UUID, job_id: UUID, sql: Session = Depends(get_db_session)) -> JobView:
    return JobView.model_validate(scoped(sql, project_id, job_id))


@router.post("/{job_id}/cancel", response_model=JobView)
def cancel_job(project_id: UUID, job_id: UUID, sql: Session = Depends(get_db_session)) -> JobView:
    row = scoped(sql, project_id, job_id, lock=True)
    if row.kind in {"claim_pdf", "claim_evidence_scan"}:
        raise ConflictError(
            "claim_document_job_protected",
            "Document jobs cannot be cancelled directly; "
            "use claim document status and retry controls",
        )
    if row.kind in {"claim_call", "claim_notification", "claim_handoff"}:
        raise ConflictError("call_cancel_required", "Cancel through the claim call API")
    if row.status in {"queued", "running"}:
        row.status = "cancelled"
        row.finished_at = sql.execute(select(func.clock_timestamp())).scalar_one()
        terminal_effect(sql, row)
        if row.kind == "document_index":
            generation = sql.get(IndexGenerationRow, UUID(row.payload["generation_id"]))
            if generation is not None and generation.status == "building":
                generation.status = "failed"
                generation.error_category = "cancelled"
    return JobView.model_validate(row)


@router.post("/{job_id}/retry", response_model=JobView)
def retry_job(project_id: UUID, job_id: UUID, sql: Session = Depends(get_db_session)) -> JobView:
    sql.execute(select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update())
    row = scoped(sql, project_id, job_id, lock=True)
    if row.status != "failed":
        raise ConflictError("job_not_retryable", "Only failed jobs can be retried")
    if row.kind not in {"document_index", "evaluation"}:
        raise ConflictError("job_not_retryable", "This job cannot be replayed")
    limit = get_settings().project_job_limit
    if row.kind == "evaluation":
        limit = min(2, limit)
    pending = sql.scalar(
        select(func.count())
        .select_from(JobRow)
        .where(
            JobRow.project_id == project_id,
            JobRow.status.in_(["queued", "running"]),
            JobRow.kind == row.kind,
        )
    )
    if int(pending or 0) >= limit:
        raise ConflictError(
            "job_capacity_exceeded", "Project job capacity reached; retry after work completes"
        )
    row.status = "queued"
    row.attempt = 0
    row.error_category = None
    row.finished_at = None
    row.available_at = sql.execute(select(func.clock_timestamp())).scalar_one()
    if row.kind == "document_index":
        sql.execute(select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update())
        generation = sql.get(IndexGenerationRow, UUID(row.payload["generation_id"]))
        if generation is None:
            raise ConflictError("job_not_retryable", "Document no longer exists")
        newest = sql.scalar(
            select(IndexGenerationRow.id)
            .where(IndexGenerationRow.document_id == generation.document_id)
            .order_by(IndexGenerationRow.created_at.desc(), IndexGenerationRow.id.desc())
            .limit(1)
        )
        if newest != generation.id:
            raise ConflictError("job_not_retryable", "A newer index generation exists")
        generation.status = "building"
        generation.error_category = None
    return JobView.model_validate(row)
