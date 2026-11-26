"""Opaque customer principals; never staff membership or operator review."""

import hashlib
import hmac
import logging
import math
import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import (
    AccessGrantRow,
    CustomerAttestationRow,
    CustomerOperationRow,
    CustomerRateRow,
    CustomerSessionRow,
)
from xymphony_api.claims.contracts import FieldMutation
from xymphony_api.claims.events import append_change, watermark
from xymphony_api.claims.form_engine import field_spec, value_hash
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.claims.service import ClaimService, digest
from xymphony_api.errors import AppError
from xymphony_api.models import OrganizationRow, ProjectRow

logger = logging.getLogger(__name__)


def secret_digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def denied() -> AppError:
    return AppError(
        code="customer_access_invalid",
        message="Access is unavailable or has expired",
        status_code=401,
    )


def admit(sql: Session, purpose: str, subject: str, limit: int) -> None:
    bucket = secret_digest(purpose + ":" + subject)
    window, now = sql.execute(
        select(func.date_trunc("minute", func.clock_timestamp()), func.clock_timestamp())
    ).one()
    count = sql.scalar(
        insert(CustomerRateRow)
        .values(bucket=bucket, window=window, count=1)
        .on_conflict_do_update(
            index_elements=[CustomerRateRow.bucket],
            set_={
                "window": window,
                "count": case(
                    (CustomerRateRow.window == window, CustomerRateRow.count + 1), else_=1
                ),
            },
        )
        .returning(CustomerRateRow.count)
    )
    if (count or 0) > limit:
        retry_after = max(1, math.ceil((window + timedelta(minutes=1) - now).total_seconds()))
        logger.warning(
            "customer_rate_limit_rejected",
            extra={
                "purpose": purpose,
                "limit": limit,
                "count": count,
                "retry_after_seconds": retry_after,
            },
        )
        raise AppError(
            code="customer_rate_limited",
            message=f"Too many requests; wait up to {retry_after} seconds before retrying.",
            status_code=429,
        )


def authenticate(sql: Session, secret: str, *, lock: bool = False) -> CustomerSessionRow:
    if not 20 <= len(secret) <= 128:
        raise denied()
    session = sql.scalar(
        select(CustomerSessionRow).where(CustomerSessionRow.secret_hash == secret_digest(secret))
    )
    if session is None:
        raise denied()
    grant_query = select(AccessGrantRow).where(AccessGrantRow.id == session.grant_id)
    if lock:
        grant_query = grant_query.with_for_update().execution_options(populate_existing=True)
    grant = sql.scalar(grant_query)
    now = sql.execute(select(func.clock_timestamp())).scalar_one()
    if (
        grant is None
        or session.revoked_at
        or grant.revoked_at
        or session.expires_at <= now
        or grant.expires_at <= now
        or session.generation != grant.generation
        or session.claim_id != grant.claim_id
        or session.project_id != grant.project_id
    ):
        raise denied()
    return session


def exchange(sql: Session, token: str, settings: AccessSettings) -> tuple[str, str]:
    settings.require()
    if not 40 <= len(token) <= 128:
        raise denied()
    grant = sql.scalar(
        select(AccessGrantRow)
        .where(AccessGrantRow.token_hash == secret_digest(token))
        .with_for_update()
    )
    now = sql.execute(select(func.clock_timestamp())).scalar_one()
    if grant is None or grant.revoked_at or grant.consumed_at or grant.expires_at <= now:
        raise denied()
    grant.consumed_at = now
    secret, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    sql.add(
        CustomerSessionRow(
            grant_id=grant.id,
            project_id=grant.project_id,
            claim_id=grant.claim_id,
            generation=grant.generation,
            secret_hash=secret_digest(secret),
            csrf_hash=secret_digest(csrf),
            expires_at=min(
                grant.expires_at, now + timedelta(seconds=settings.customer_session_seconds)
            ),
        )
    )
    sql.flush()
    return secret, csrf


def check_csrf(session: CustomerSessionRow, csrf: str) -> None:
    if not hmac.compare_digest(session.csrf_hash, secret_digest(csrf)):
        raise AppError(
            code="customer_csrf_invalid",
            message="Refresh the claim before continuing",
            status_code=403,
        )


class CustomerRepository(ClaimRepository):
    principal_kind = "customer"

    def __init__(self, sql: Session, secret: str) -> None:
        self.secret = secret
        self.customer = authenticate(sql, secret)
        super().__init__(sql, self.customer.project_id, None)

    def authorize(self, *, write: bool = False) -> tuple[UUID, str]:
        if write:
            self.sql.scalar(
                select(OrganizationRow.id)
                .join(ProjectRow)
                .where(ProjectRow.id == self.project_id)
                .with_for_update(of=OrganizationRow)
            )
        self.customer = authenticate(self.sql, self.secret, lock=write)
        org = self.sql.scalar(
            select(ProjectRow.organization_id).where(ProjectRow.id == self.project_id)
        )
        assert org is not None
        return org, "customer"

    def claim(self, claim_id: UUID, *, lock: bool = False) -> ClaimRequestRow:
        if claim_id != self.customer.claim_id:
            raise denied()
        return super().claim(claim_id, lock=lock)


class CustomerClaimService(ClaimService):
    repo: CustomerRepository

    def __init__(self, sql: Session, secret: str) -> None:
        self.sql = sql
        self.repo = CustomerRepository(sql, secret)

    def snapshot(self) -> dict[str, Any]:
        from xymphony_api.claims.intake import submission

        # Shared organization lock serializes snapshot/call-event watermarks with
        # all existing domain writers; no transaction survives the HTTP request.
        self.repo.authorize(write=True)
        snapshot = self.get(self.repo.customer.claim_id)
        form = snapshot.form.model_dump(mode="json")
        for spec in snapshot.form.definition.fields:
            state = form["fields"][spec.id]
            state.pop("confirmation", None)
            if not spec.customer_editable:
                state["value"] = None
        submitted = submission(self.sql, snapshot.claim.claim_id)
        terminal = snapshot.claim.status in {"completed", "cancelled"} or submitted is not None
        proofs = self.sql.scalars(
            select(CustomerAttestationRow).where(
                CustomerAttestationRow.claim_id == snapshot.claim.claim_id,
                CustomerAttestationRow.invalidated_at.is_(None),
            )
        ).all()
        from xymphony_api.telephony.models import CallRequestRow

        calls = self.sql.scalars(
            select(CallRequestRow)
            .where(CallRequestRow.claim_id == snapshot.claim.claim_id)
            .order_by(CallRequestRow.created_at.desc())
            .limit(10)
        ).all()
        return dict(
            claim=dict(
                claim_id=str(snapshot.claim.claim_id),
                claim_reference=snapshot.claim.claim_reference,
                status=snapshot.claim.status.value,
                revision=snapshot.claim.revision,
            ),
            form=form,
            watermark=watermark(self.sql, snapshot.claim.claim_id),
            permissions=dict(
                can_edit=not terminal,
                can_attest=not terminal,
                read_only_reason=(
                    "This intake has been submitted"
                    if submitted
                    else "This claim is terminal"
                    if terminal
                    else None
                ),
            ),
            attestations=[
                dict(
                    field_id=p.field_id,
                    field_revision=p.field_revision,
                    text_version=p.text_version,
                )
                for p in proofs
            ],
            calls=[
                dict(state=c.state, revision=c.revision, scheduled_at=c.scheduled_at.isoformat())
                for c in calls
            ],
        )

    def mutate(self, field_id: str, body: FieldMutation, key: str, action: str) -> dict[str, Any]:
        from xymphony_api.claims.intake import submission

        self.repo.authorize(write=True)
        if submission(self.sql, self.repo.customer.claim_id):
            raise AppError(
                code="intake_submitted", message="Submitted intake is read-only", status_code=409
            )
        snapshot = self.get(self.repo.customer.claim_id)
        self._editable(self.repo.claim(snapshot.claim.claim_id, lock=True))
        spec = field_spec(snapshot.form.definition, field_id)
        if not spec.customer_editable:
            raise AppError(
                code="customer_field_forbidden",
                message="This field requires operator review",
                status_code=403,
            )
        if not 1 <= len(key) <= 128 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise AppError(
                code="claim_invalid_idempotency_key", message="Invalid request key", status_code=422
            )
        fingerprint = digest(dict(field=field_id, body=body.model_dump(mode="json"), action=action))
        previous = self.sql.scalar(
            select(CustomerOperationRow).where(
                CustomerOperationRow.customer_session_id == self.repo.customer.id,
                CustomerOperationRow.request_key == key,
            )
        )
        if previous:
            if previous.input_hash != fingerprint:
                raise AppError(
                    code="claim_idempotency_conflict",
                    message="Request key already used",
                    status_code=409,
                )
            return previous.result
        current = snapshot.form.fields[field_id]
        if (
            snapshot.form.form_revision != body.expected_form_revision
            or current.revision != body.expected_field_revision
        ):
            raise AppError(
                code="claim_revision_conflict",
                message="The claim changed; review your draft",
                status_code=409,
                details={"snapshot": self.snapshot()},
            )
        if action == "attested":
            if current.value is None or current.status in {
                "pending",
                "needs_correction",
                "not_applicable",
            }:
                raise AppError(
                    code="claim_attestation_invalid",
                    message="Save a valid value before attesting",
                    status_code=409,
                )
            self.sql.add(
                CustomerAttestationRow(
                    claim_id=snapshot.claim.claim_id,
                    project_id=self.repo.project_id,
                    customer_session_id=self.repo.customer.id,
                    field_id=field_id,
                    value_hash=value_hash(current.value),
                    claim_revision=snapshot.claim.revision,
                    form_revision=snapshot.form.form_revision,
                    field_revision=current.revision,
                )
            )
            append_change(
                self.sql, snapshot.claim.claim_id, self.repo.project_id, category="attestation"
            )
        else:
            # Private receipt has a customer principal, never a staff review actor.
            internal_key = "customer:" + str(self.repo.customer.id) + ":" + secret_digest(key)[:32]
            self.mutate_field(snapshot.claim.claim_id, field_id, body, internal_key, action)
        result = self.snapshot()
        self.sql.add(
            CustomerOperationRow(
                claim_id=snapshot.claim.claim_id,
                project_id=self.repo.project_id,
                customer_session_id=self.repo.customer.id,
                request_key=key,
                input_hash=fingerprint,
                result=result,
            )
        )
        self.sql.flush()
        return result
