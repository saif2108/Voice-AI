"""Revision-bound review/confirmation and private evidence/export commands.

Callers own transactions. All domain writes use existing authorization and
aggregate lock order. CPU/file/scanner I/O happens before/outside transactions.
"""

from typing import Any
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy import func, select

from xymphony_api.claims.contracts import ExpectedClaim, utcnow
from xymphony_api.claims.events import append_change
from xymphony_api.claims.evidence_files import MAX_CLAIM_BYTES, MAX_COUNT, sha
from xymphony_api.claims.form_engine import condition_value
from xymphony_api.claims.review_models import (
    EvidenceRow,
    ExportRow,
    FinalSnapshotRow,
    ReviewOperationRow,
)
from xymphony_api.claims.service import ClaimService, digest
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.job_models import JobRow


class ReviewExpected(ExpectedClaim):
    expected_form_revision: int = Field(strict=True, ge=1)


class ConfirmReview(ReviewExpected):
    snapshot_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    text_version: str = Field(pattern="^final-intake-accuracy-v1$")


class EvidenceDecision(ExpectedClaim):
    expected_evidence_revision: int = Field(strict=True, ge=1)
    decision: str = Field(pattern="^(accepted|rejected)$")
    rejection_code: str | None = Field(
        default=None, pattern="^(unreadable|wrong_document|incomplete|replacement_required)$"
    )


class UploadEvidence(ExpectedClaim):
    requirement_id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$")
    replaces_id: UUID | None = None


def evidence_states(sql: Any, claim_id: UUID) -> dict[str, str]:
    rows = sql.scalars(select(EvidenceRow).where(EvidenceRow.claim_id == claim_id)).all()
    result = {}
    for row in rows:
        if row.review_status == "superseded":
            continue
        result[row.requirement_id] = (
            "completed"
            if row.scan_status == "clean" and row.review_status == "accepted"
            else "pending"
        )
    return result


class ReviewService:
    def __init__(self, claims: ClaimService) -> None:
        self.claims = claims
        self.repo = claims.repo
        self.sql = claims.sql

    def principal(self) -> str:
        if getattr(self.repo, "principal_kind", "") == "customer":
            return "customer:" + str(self.repo.customer.id)  # type: ignore[attr-defined]
        return "staff:" + str(self.repo.actor_id)

    def lock(self, claim_id: UUID, write: bool = False) -> Any:
        self.repo.authorize(write=write)
        return self.repo.claim(claim_id, lock=True)

    def rows(self, claim_id: UUID) -> list[EvidenceRow]:
        return list(
            self.sql.scalars(
                select(EvidenceRow)
                .where(
                    EvidenceRow.claim_id == claim_id, EvidenceRow.project_id == self.repo.project_id
                )
                .order_by(EvidenceRow.created_at, EvidenceRow.id)
            ).all()
        )

    @staticmethod
    def evidence_view(row: EvidenceRow) -> dict[str, Any]:
        return dict(
            id=str(row.id),
            requirement_id=row.requirement_id,
            filename=row.filename,
            media_type=row.media_type,
            size=row.size,
            content_hash=row.content_hash,
            revision=row.revision,
            upload_status="uploaded",
            scan_status=row.scan_status,
            review_status=row.review_status,
            rejection_code=row.rejection_code,
            replaces_id=str(row.replaces_id) if row.replaces_id else None,
            created_at=row.created_at.isoformat(),
        )

    def _snapshot(self, claim_id: UUID) -> tuple[dict[str, Any], list[dict[str, str]]]:
        snapshot = self.claims.get(claim_id)
        evidence = [self.evidence_view(row) for row in self.rows(claim_id)]
        blockers = [
            dict(code="requirement_incomplete", requirement_id=key)
            for key in snapshot.form.progress.blockers
        ]
        for item in evidence:
            if item["review_status"] == "superseded":
                continue
            requirement = next(
                (r for r in snapshot.form.requirements if r.id == item["requirement_id"]), None
            )
            if (
                requirement is None
                or not requirement.required
                or requirement.status in {"not_applicable", "completed"}
            ):
                continue
            code = "evidence_" + (
                "scan_" + item["scan_status"]
                if item["scan_status"] != "clean"
                else "review_" + item["review_status"]
            )
            blockers.append(dict(code=code, requirement_id=item["requirement_id"]))
        if snapshot.claim.status in {"registered", "scheduled", "completed", "cancelled"}:
            blockers.append(dict(code="claim_lifecycle_blocked", requirement_id="lifecycle"))
        fields = [
            dict(
                id=spec.id,
                label=spec.label,
                value=snapshot.form.fields[spec.id].value if spec.customer_editable else None,
                managed_by_operator=not spec.customer_editable,
                status=snapshot.form.fields[spec.id].status,
            )
            for spec in snapshot.form.definition.fields
        ]
        data = dict(
            confirmation_text_version="final-intake-accuracy-v1",
            claim_reference=snapshot.claim.claim_reference,
            claim_revision=snapshot.claim.revision,
            form_revision=snapshot.form.form_revision,
            schema_id=str(snapshot.claim.schema_id),
            schema_version=snapshot.form.schema_version,
            fields=fields,
            requirements=[r.model_dump(mode="json") for r in snapshot.form.requirements],
            evidence=[r for r in evidence if r["review_status"] != "superseded"],
        )
        return data, blockers

    def review(self, claim_id: UUID) -> dict[str, Any]:
        from xymphony_api.claims.intake import submission, voice_settling

        self.lock(claim_id, write=self.principal().startswith("customer:"))
        data, blockers = self._snapshot(claim_id)
        if voice_settling(self.sql, claim_id):
            blockers.append(dict(code="claim_voice_settling", requirement_id="conversation"))
        fingerprint = digest(data)
        latest = self.sql.scalar(
            select(FinalSnapshotRow)
            .where(FinalSnapshotRow.claim_id == claim_id)
            .order_by(FinalSnapshotRow.confirmed_at.desc())
            .limit(1)
        )
        _, role = self.repo.authorize()
        terminal = self.repo.claim(claim_id).status in {"completed", "cancelled"}
        submitted = submission(self.sql, claim_id)
        result = dict(
            submission=submitted,
            snapshot=data,
            snapshot_digest=fingerprint,
            blockers=blockers,
            ready=not blockers,
            generated_at=utcnow().isoformat(),
            evidence=[self.evidence_view(row) for row in self.rows(claim_id)],
            confirmation=dict(
                id=str(latest.id),
                current=latest.digest == fingerprint,
                confirmed_at=latest.confirmed_at.isoformat(),
            )
            if latest
            else None,
            permissions=dict(
                can_confirm=role == "customer" and not blockers and submitted is None,
                can_upload=not terminal
                and role in {"customer", "owner", "admin", "developer"}
                and not (role == "customer" and submitted is not None),
                can_export=role in {"customer", "owner", "admin", "developer"},
                can_review=role in {"owner", "admin"} and not terminal,
            ),
            exports=[
                self.export_view(row)
                for row in self.sql.scalars(
                    select(ExportRow)
                    .where(ExportRow.claim_id == claim_id)
                    .order_by(ExportRow.created_at.desc())
                    .limit(20)
                )
            ],
        )
        if role != "customer":
            history = self.sql.scalars(
                select(ReviewOperationRow)
                .where(
                    ReviewOperationRow.claim_id == claim_id,
                    ReviewOperationRow.project_id == self.repo.project_id,
                )
                .order_by(ReviewOperationRow.created_at.desc())
                .limit(100)
            ).all()
            result["decision_history"] = [
                dict(
                    evidence_id=item.result["id"],
                    revision=item.result["revision"],
                    decision=item.result["review_status"],
                    rejection_code=item.result.get("rejection_code"),
                    actor=item.principal,
                    at=item.created_at.isoformat(),
                )
                for item in history
                if item.result.get("review_status") in {"accepted", "rejected"}
            ]
        return result

    def replay(
        self, claim_id: UUID, key: str, action: str, body: Any
    ) -> tuple[str, dict[str, Any] | None]:
        if not 1 <= len(key) <= 128 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ConflictError("claim_invalid_idempotency_key", "Invalid operation key")
        fingerprint = digest(dict(claim=str(claim_id), action=action, body=body))
        row = self.sql.scalar(
            select(ReviewOperationRow).where(
                ReviewOperationRow.project_id == self.repo.project_id,
                ReviewOperationRow.principal == self.principal(),
                ReviewOperationRow.request_key == key,
            )
        )
        if row and (row.claim_id != claim_id or row.input_hash != fingerprint):
            raise ConflictError("claim_idempotency_conflict", "Operation key already used")
        return fingerprint, row.result if row else None

    def receipt(
        self, claim_id: UUID, key: str, fingerprint: str, result: dict[str, Any]
    ) -> dict[str, Any]:
        self.sql.add(
            ReviewOperationRow(
                project_id=self.repo.project_id,
                claim_id=claim_id,
                principal=self.principal(),
                request_key=key,
                input_hash=fingerprint,
                result=result,
            )
        )
        self.sql.flush()
        return result

    def changed(self, claim: Any, category: str) -> None:
        claim.revision += 1
        claim.updated_at = utcnow()
        if claim.status == "ready_for_review":
            claim.status = "in_progress"
        append_change(self.sql, claim.id, claim.project_id, category=category)

    def enqueue(self, claim_id: UUID, kind: str, payload: dict[str, str]) -> None:
        from xymphony_api.config import get_settings

        pending = self.sql.scalar(
            select(func.count())
            .select_from(JobRow)
            .where(
                JobRow.project_id == self.repo.project_id,
                JobRow.status.in_(["queued", "running"]),
            )
        )
        if int(pending or 0) >= get_settings().project_job_limit:
            raise AppError(
                code="job_capacity_exceeded",
                message="Project job capacity reached",
                status_code=429,
            )
        organization, _ = self.repo.authorize()
        self.sql.add(
            JobRow(
                id=uuid4(),
                organization_id=organization,
                project_id=self.repo.project_id,
                kind=kind,
                status="queued",
                payload=payload,
            )
        )

    def upload(
        self, claim_id: UUID, body: UploadEvidence, key: str, filename: str, media: str, data: bytes
    ) -> dict[str, Any]:
        claim = self.lock(claim_id, True)
        fingerprint, previous = self.replay(
            claim_id,
            key,
            "upload",
            dict(body=body.model_dump(mode="json"), filename=filename, media=media, hash=sha(data)),
        )
        if previous is not None:
            return previous
        from xymphony_api.claims.intake import submission

        if self.principal().startswith("customer:") and submission(self.sql, claim_id):
            raise ConflictError("intake_submitted", "Submitted intake is read-only")
        self.claims._editable(claim)
        if claim.revision != body.expected_claim_revision:
            raise ConflictError("claim_revision_conflict", "Claim changed; review before uploading")
        snapshot = self.claims.get(claim_id)
        requirement = next(
            (
                r
                for r in snapshot.form.definition.requirements
                if r.id == body.requirement_id and r.document_id
            ),
            None,
        )
        if (
            requirement is None
            or condition_value(requirement.applicable_when, snapshot.form.fields) is not True
        ):
            raise ConflictError(
                "evidence_requirement_invalid", "Document requirement is not applicable"
            )
        rows = self.rows(claim_id)
        if len(rows) >= MAX_COUNT or sum(row.size for row in rows) + len(data) > MAX_CLAIM_BYTES:
            raise ConflictError(
                "evidence_quota_exceeded", "Claim evidence limit reached; contact your operator"
            )
        active = next(
            (
                r
                for r in rows
                if r.requirement_id == body.requirement_id and r.review_status != "superseded"
            ),
            None,
        )
        if (active.id if active else None) != body.replaces_id:
            raise ConflictError(
                "evidence_replacement_conflict", "Review the current document before replacing it"
            )
        if active:
            active.review_status = "superseded"
            active.revision += 1
        row = EvidenceRow(
            id=uuid4(),
            project_id=claim.project_id,
            claim_id=claim.id,
            requirement_id=body.requirement_id,
            replaces_id=body.replaces_id,
            filename=filename,
            media_type=media,
            size=len(data),
            content_hash=sha(data),
            content=data,
            revision=1,
            scan_status="pending",
            review_status="pending",
            uploaded_by=self.principal(),
        )
        self.sql.add(row)
        self.sql.flush()
        self.enqueue(claim_id, "claim_evidence_scan", dict(evidence_id=str(row.id)))
        self.changed(claim, "evidence_uploaded")
        return self.receipt(claim_id, key, fingerprint, self.evidence_view(row))

    def evidence(self, claim_id: UUID, evidence_id: UUID) -> EvidenceRow:
        row = self.sql.scalar(
            select(EvidenceRow).where(
                EvidenceRow.id == evidence_id,
                EvidenceRow.claim_id == claim_id,
                EvidenceRow.project_id == self.repo.project_id,
            )
        )
        if row is None:
            raise NotFoundError("Evidence not found")
        return row

    def decide(
        self, claim_id: UUID, evidence_id: UUID, body: EvidenceDecision, key: str
    ) -> dict[str, Any]:
        claim = self.lock(claim_id, True)
        _, role = self.repo.authorize(write=True)
        if role not in {"owner", "admin"}:
            raise AppError(
                code="forbidden",
                message="Evidence review requires an authorized operator",
                status_code=403,
            )
        fingerprint, previous = self.replay(
            claim_id, key, "review:" + str(evidence_id), body.model_dump(mode="json")
        )
        if previous is not None:
            return previous
        self.claims._editable(claim)
        row = self.evidence(claim_id, evidence_id)
        if (
            claim.revision != body.expected_claim_revision
            or row.revision != body.expected_evidence_revision
        ):
            raise ConflictError(
                "claim_revision_conflict", "Document or claim changed; review again"
            )
        if row.review_status == "superseded" or (
            body.decision == "accepted" and row.scan_status != "clean"
        ):
            raise ConflictError(
                "evidence_not_reviewable", "A current document must pass scanning before acceptance"
            )
        if (body.decision == "rejected") != (body.rejection_code is not None):
            raise ConflictError(
                "evidence_reason_required", "Provide a rejection reason only for rejection"
            )
        row.review_status = body.decision
        row.rejection_code = body.rejection_code
        row.reviewed_by = self.principal()
        row.reviewed_at = utcnow()
        row.revision += 1
        self.changed(claim, "evidence_reviewed")
        return self.receipt(claim_id, key, fingerprint, self.evidence_view(row))

    def rescan(
        self, claim_id: UUID, evidence_id: UUID, body: ExpectedClaim, key: str
    ) -> dict[str, Any]:
        claim = self.lock(claim_id, True)
        _, role = self.repo.authorize(write=True)
        if role not in {"owner", "admin"}:
            raise AppError(
                code="forbidden", message="Only operators may retry scanning", status_code=403
            )
        fingerprint, previous = self.replay(
            claim_id, key, "rescan:" + str(evidence_id), body.model_dump(mode="json")
        )
        if previous is not None:
            return previous
        self.claims._editable(claim)
        row = self.evidence(claim_id, evidence_id)
        if (
            claim.revision != body.expected_claim_revision
            or row.scan_status != "unavailable"
            or row.review_status == "superseded"
        ):
            raise ConflictError(
                "evidence_rescan_conflict", "Refresh the document before retrying scanning"
            )
        row.scan_status = "pending"
        row.revision += 1
        self.enqueue(claim_id, "claim_evidence_scan", dict(evidence_id=str(row.id)))
        self.changed(claim, "evidence_scan_pending")
        return self.receipt(claim_id, key, fingerprint, self.evidence_view(row))

    def confirm(self, claim_id: UUID, body: ConfirmReview, key: str) -> dict[str, Any]:
        self.lock(claim_id, True)
        if not self.principal().startswith("customer:"):
            raise AppError(
                code="forbidden",
                message="Customer confirmation requires customer access",
                status_code=403,
            )
        fingerprint, previous = self.replay(claim_id, key, "confirm", body.model_dump(mode="json"))
        if previous is not None:
            return previous
        data, blockers = self._snapshot(claim_id)
        if (
            data["claim_revision"] != body.expected_claim_revision
            or data["form_revision"] != body.expected_form_revision
            or digest(data) != body.snapshot_digest
        ):
            raise ConflictError(
                "claim_revision_conflict", "Claim changed; review the current revision"
            )
        if blockers:
            raise ConflictError("claim_not_ready", "Resolve the review blockers before confirming")
        row = self.sql.scalar(
            select(FinalSnapshotRow).where(
                FinalSnapshotRow.claim_id == claim_id,
                FinalSnapshotRow.claim_revision == body.expected_claim_revision,
                FinalSnapshotRow.form_revision == body.expected_form_revision,
            )
        )
        if row is None:
            count = self.sql.scalar(
                select(func.count())
                .select_from(FinalSnapshotRow)
                .where(FinalSnapshotRow.claim_id == claim_id)
            )
            if int(count or 0) >= 20:
                raise ConflictError(
                    "claim_snapshot_limit",
                    "Confirmation history limit reached; contact your operator",
                )
            row = FinalSnapshotRow(
                id=uuid4(),
                project_id=self.repo.project_id,
                claim_id=claim_id,
                claim_revision=body.expected_claim_revision,
                form_revision=body.expected_form_revision,
                schema_id=UUID(data["schema_id"]),
                schema_version=data["schema_version"],
                customer_session_id=self.repo.customer.id,  # type: ignore[attr-defined]
                snapshot=data,
                digest=digest(data),
                confirmed_at=utcnow(),
            )
            self.sql.add(row)
            append_change(self.sql, claim_id, self.repo.project_id, category="final_confirmation")
        return self.receipt(
            claim_id,
            key,
            fingerprint,
            dict(
                confirmation_id=str(row.id),
                claim_revision=row.claim_revision,
                form_revision=row.form_revision,
                snapshot_digest=row.digest,
            ),
        )

    def export_view(self, row: ExportRow) -> dict[str, Any]:
        source = self.sql.get(FinalSnapshotRow, row.snapshot_id)
        assert source
        claim = self.repo.claim(row.claim_id)
        return dict(
            id=str(row.id),
            status=row.status,
            claim_revision=source.claim_revision,
            form_revision=source.form_revision,
            snapshot_digest=source.digest,
            current=source.claim_revision == claim.revision,
            content_hash=row.content_hash,
            error_code=row.error_code,
            created_at=row.created_at.isoformat(),
        )

    def request_export(self, claim_id: UUID, body: ReviewExpected, key: str) -> dict[str, Any]:
        claim = self.lock(claim_id, True)
        fingerprint, previous = self.replay(claim_id, key, "export", body.model_dump(mode="json"))
        if previous is not None:
            return previous
        data, blockers = self._snapshot(claim_id)
        source = self.sql.scalar(
            select(FinalSnapshotRow).where(
                FinalSnapshotRow.claim_id == claim_id,
                FinalSnapshotRow.claim_revision == body.expected_claim_revision,
                FinalSnapshotRow.form_revision == body.expected_form_revision,
            )
        )
        if (
            blockers
            or claim.revision != body.expected_claim_revision
            or source is None
            or source.digest != digest(data)
        ):
            raise ConflictError(
                "claim_confirmation_required",
                "Confirm the current eligible revision before requesting a PDF",
            )
        row = self.sql.scalar(select(ExportRow).where(ExportRow.snapshot_id == source.id))
        if row is None:
            row = ExportRow(
                id=uuid4(),
                project_id=self.repo.project_id,
                claim_id=claim_id,
                snapshot_id=source.id,
                status="queued",
            )
            self.sql.add(row)
            self.sql.flush()
            self.enqueue(claim_id, "claim_pdf", dict(export_id=str(row.id)))
            append_change(self.sql, claim_id, self.repo.project_id, category="export_queued")
        elif row.status == "failed":
            row.status = "queued"
            row.error_code = None
            self.enqueue(claim_id, "claim_pdf", dict(export_id=str(row.id)))
            append_change(self.sql, claim_id, self.repo.project_id, category="export_queued")
        return self.receipt(claim_id, key, fingerprint, self.export_view(row))

    def export(self, claim_id: UUID, export_id: UUID) -> ExportRow:
        row = self.sql.scalar(
            select(ExportRow).where(
                ExportRow.id == export_id,
                ExportRow.claim_id == claim_id,
                ExportRow.project_id == self.repo.project_id,
            )
        )
        if row is None:
            raise NotFoundError("Export not found")
        return row

    def content(self, claim_id: UUID, object_id: UUID, export: bool) -> tuple[bytes, str]:
        self.lock(claim_id, True)
        if export:
            pdf = self.export(claim_id, object_id)
            if pdf.status != "ready" or pdf.content is None:
                raise ConflictError("export_not_ready", "PDF is not ready")
            data, expected = pdf.content, pdf.content_hash
            media = "application/pdf"
        else:
            evidence = self.evidence(claim_id, object_id)
            if evidence.scan_status != "clean":
                raise ConflictError(
                    "evidence_quarantined", "Document download is blocked until scanning passes"
                )
            data, expected = evidence.content, evidence.content_hash
            media = evidence.media_type
        if sha(data) != expected:
            raise ConflictError("document_integrity_failed", "Document failed integrity validation")
        return data, media
