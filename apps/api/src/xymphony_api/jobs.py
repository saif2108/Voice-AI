"""Bounded PostgreSQL job claims, leases and fenced completion."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.job_models import IndexGenerationRow, JobRow
from xymphony_api.models import EvaluationRunRow, WorkerProcessRow

JOB_LEASE_SECONDS = 30


def terminal_effect(sql: Session, job: JobRow) -> None:
    if job.kind == "claim_handoff":
        from xymphony_api.telephony.handoff_jobs import terminal_handoff_effect

        terminal_handoff_effect(sql, job)
    if job.kind == "claim_call_media":
        from xymphony_api.claims.media_jobs import terminal_media_effect

        terminal_media_effect(sql, job)
    if job.kind in {"claim_pdf", "claim_evidence_scan"}:
        from xymphony_api.claims.review_jobs import terminal_review_effect

        terminal_review_effect(sql, job)
    if job.kind == "document_index":
        generation = sql.get(IndexGenerationRow, UUID(job.payload["generation_id"]))
        if generation is not None and generation.status == "building":
            generation.status = "failed"
            generation.error_category = job.error_category or job.status
    elif job.kind == "evaluation":
        run = sql.get(EvaluationRunRow, UUID(job.payload["run_id"]))
        if run is not None and run.status not in {"completed", "cancelled"}:
            run.status = job.status
            run.ended_at = sql.execute(select(func.clock_timestamp())).scalar_one()


class JobLedger:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def claim(
        self,
        worker_id: UUID,
        *,
        kinds: tuple[str, ...] | None = None,
        project_id: UUID | None = None,
    ) -> JobRow | None:
        with self.factory.begin() as sql:
            process = sql.get(WorkerProcessRow, worker_id, with_for_update=True)
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            if process is not None:
                if process.status != "active" or process.lease_expires_at <= now:
                    return None
                occupied = sql.scalar(
                    select(func.count())
                    .select_from(JobRow)
                    .where(
                        JobRow.worker_id == worker_id,
                        JobRow.status == "running",
                        JobRow.lease_expires_at > now,
                    )
                )
                if int(occupied or 0) >= process.capacity:
                    return None
            row = sql.scalar(
                select(JobRow)
                .where(
                    JobRow.kind.in_(kinds)
                    if kinds is not None
                    else JobRow.kind.not_in(
                        (
                            "claim_call",
                            "claim_notification",
                            "claim_pdf",
                            "claim_evidence_scan",
                            "claim_call_media",
                            "claim_handoff",
                        )
                    ),
                    JobRow.project_id == project_id if project_id is not None else true(),
                    or_(
                        and_(JobRow.status == "queued", JobRow.available_at <= now),
                        and_(JobRow.status == "running", JobRow.lease_expires_at <= now),
                    ),
                )
                .order_by(JobRow.available_at, JobRow.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                return None
            if row.attempt >= row.max_attempts:
                row.status = "failed"
                row.error_category = "attempts_exhausted"
                row.finished_at = now
                terminal_effect(sql, row)
                return None
            row.attempt += 1
            row.generation += 1
            row.status = "running"
            row.worker_id = worker_id
            row.started_at = now
            row.lease_expires_at = now + timedelta(seconds=JOB_LEASE_SECONDS)
            sql.flush()
            sql.expunge(row)
            return row

    @staticmethod
    def assert_owner(sql: Session, job: JobRow) -> JobRow:
        row = sql.get(JobRow, job.id, with_for_update=True, populate_existing=True)
        now = sql.execute(select(func.clock_timestamp())).scalar_one()
        if (
            row is None
            or row.status != "running"
            or row.worker_id != job.worker_id
            or row.generation != job.generation
            or row.lease_expires_at is None
            or row.lease_expires_at <= now
        ):
            raise RuntimeError("job ownership lost")
        if row.worker_id is not None:
            process = sql.get(WorkerProcessRow, row.worker_id, populate_existing=True)
            if process is not None and (
                process.status == "stopped" or process.lease_expires_at <= now
            ):
                raise RuntimeError("job process ownership lost")
        return row

    def heartbeat(self, job: JobRow) -> None:
        with self.factory.begin() as sql:
            row = self.assert_owner(sql, job)
            row.lease_expires_at = sql.execute(
                select(func.clock_timestamp())
            ).scalar_one() + timedelta(seconds=JOB_LEASE_SECONDS)

    def finish(self, job: JobRow) -> None:
        with self.factory.begin() as sql:
            current = sql.get(JobRow, job.id, with_for_update=True)
            if (
                current is not None
                and current.status == "completed"
                and current.worker_id == job.worker_id
                and current.generation == job.generation
            ):
                return
            row = self.assert_owner(sql, job)
            row.status = "completed"
            row.finished_at = sql.execute(select(func.clock_timestamp())).scalar_one()

    def fail(self, job: JobRow, *, category: str, retryable: bool) -> None:
        with self.factory.begin() as sql:
            row = self.assert_owner(sql, job)
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            row.error_category = category[:64]
            if retryable and row.attempt < row.max_attempts:
                row.status = "queued"
                row.available_at = now + timedelta(seconds=min(60, 2**row.attempt))
            else:
                row.status = "failed"
                row.finished_at = now
                terminal_effect(sql, row)
