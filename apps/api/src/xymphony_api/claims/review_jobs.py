"""Existing leased jobs, with bounded I/O between short prepare/publish transactions."""

import copy
from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.events import append_change
from xymphony_api.claims.evidence_files import ScanResult, scan, sha
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.review_models import EvidenceRow, ExportRow, FinalSnapshotRow
from xymphony_api.errors import AppError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import OrganizationRow, ProjectRow


def terminal_review_effect(sql: Session, job: JobRow) -> None:
    """Exhausted leases/errors must not leave UI permanently pending."""
    if job.kind == "claim_pdf":
        export = sql.get(ExportRow, UUID(job.payload["export_id"]))
        if export is not None and export.project_id == job.project_id:
            domain_lock(sql, job, export.claim_id)
            if export.status != "ready":
                export.status = "failed"
                export.error_code = "pdf_generation_failed"
                append_change(sql, export.claim_id, job.project_id, category="export_failed")
    elif job.kind == "claim_evidence_scan":
        evidence = sql.get(EvidenceRow, UUID(job.payload["evidence_id"]))
        if evidence is not None and evidence.project_id == job.project_id:
            claim = domain_lock(sql, job, evidence.claim_id)
            if evidence.scan_status == "pending" and evidence.review_status != "superseded":
                evidence.scan_status = "unavailable"
                evidence.revision += 1
                claim.revision += 1
                claim.updated_at = utcnow()
                append_change(sql, claim.id, job.project_id, category="evidence_scan_unavailable")


def domain_lock(sql: Session, job: JobRow, claim_id: UUID) -> ClaimRequestRow:
    sql.scalar(
        select(OrganizationRow)
        .join(ProjectRow)
        .where(ProjectRow.id == job.project_id)
        .with_for_update(of=OrganizationRow)
    )
    claim = sql.get(ClaimRequestRow, claim_id, with_for_update=True)
    if claim is None or claim.project_id != job.project_id:
        raise AppError(
            code="claim_job_scope", message="Invalid document job scope", status_code=403
        )
    return claim


def execute_scan(
    factory: sessionmaker[Session], job: JobRow, scanner: Callable[[bytes], ScanResult] = scan
) -> None:
    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        row = sql.get(EvidenceRow, UUID(job.payload["evidence_id"]))
        if row is None or row.project_id != job.project_id:
            raise ValueError("Invalid evidence job scope")
        if row.scan_status != "pending" or row.review_status == "superseded":
            return
        identifier, claim_id, revision = row.id, row.claim_id, row.revision
        data, expected = row.content, row.content_hash
    if sha(data) != expected:
        result: ScanResult = "infected"
    else:
        result = scanner(data)
    if result not in {"clean", "infected", "unavailable"}:
        result = "unavailable"
    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        claim = domain_lock(sql, job, claim_id)
        row = sql.get(EvidenceRow, identifier, populate_existing=True)
        assert row
        if (
            row.revision != revision
            or row.review_status == "superseded"
            or row.scan_status != "pending"
        ):
            return
        row.scan_status = result
        row.revision += 1
        from xymphony_api.claims.contracts import FormSchema
        from xymphony_api.claims.models import ClaimSchemaRow
        from xymphony_api.claims.service import digest

        schema = sql.get(ClaimSchemaRow, claim.schema_id)
        assert schema and digest(schema.definition) == schema.definition_hash
        definition = FormSchema.model_validate(schema.definition)
        requirement = next(r for r in definition.requirements if r.id == row.requirement_id)
        if result == "clean" and not requirement.document_review_required:
            row.review_status = "accepted"
            row.reviewed_by = "system:clean-scan-policy"
            row.reviewed_at = utcnow()
        if result == "infected":
            row.review_status = "rejected"
            row.rejection_code = "unsafe_content"
        claim.revision += 1
        claim.updated_at = utcnow()
        if claim.status == "ready_for_review":
            claim.status = "in_progress"
        append_change(sql, claim.id, claim.project_id, category="evidence_scanned")


def execute_pdf(
    factory: sessionmaker[Session],
    job: JobRow,
    renderer: Callable[[dict[str, Any]], bytes] | None = None,
) -> None:
    from xymphony_api.claims.summary_pdf import render_pdf

    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        row = sql.get(ExportRow, UUID(job.payload["export_id"]))
        if row is None or row.project_id != job.project_id:
            raise ValueError("Invalid export job scope")
        domain_lock(sql, job, row.claim_id)
        if row.status == "ready":
            return
        source = sql.get(FinalSnapshotRow, row.snapshot_id)
        assert source
        snapshot = copy.deepcopy(source.snapshot)
        expected = source.digest
        confirmed_at = source.confirmed_at.isoformat()
        generated_at = row.created_at.isoformat()
        export_id, claim_id = row.id, row.claim_id
        row.status = "generating"
        append_change(sql, claim_id, job.project_id, category="export_generating")
    from xymphony_api.claims.service import digest

    try:
        if digest(snapshot) != expected:
            raise ValueError("Invalid snapshot digest")
        content = (renderer or render_pdf)(
            {**snapshot, "confirmed_at": confirmed_at, "generated_at": generated_at}
        )
        if not content.startswith(b"%PDF-") or len(content) > 5 * 1024 * 1024:
            raise ValueError("Invalid PDF output")
    except Exception:
        with factory.begin() as sql:
            JobLedger.assert_owner(sql, job)
            domain_lock(sql, job, claim_id)
            failed = sql.get(ExportRow, export_id)
            assert failed
            failed.status = "failed"
            failed.error_code = "pdf_generation_failed"
            append_change(sql, claim_id, job.project_id, category="export_failed")
        raise
    with factory.begin() as sql:
        JobLedger.assert_owner(sql, job)
        domain_lock(sql, job, claim_id)
        ready = sql.get(ExportRow, export_id)
        assert ready
        ready.content = content
        ready.content_hash = sha(content)
        ready.status = "ready"
        ready.error_code = None
        ready.completed_at = utcnow()
        append_change(sql, claim_id, job.project_id, category="export_ready")
