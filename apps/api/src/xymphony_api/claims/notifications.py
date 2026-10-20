"""Authorized access-link commands. Network operations belong to the worker."""

import secrets
from datetime import timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import AccessGrantRow, CustomerSessionRow
from xymphony_api.claims.contracts import Contract, utcnow
from xymphony_api.claims.customer_access import secret_digest
from xymphony_api.claims.messaging import MessagingSettings
from xymphony_api.claims.notification_models import (
    NotificationAttemptRow,
    NotificationCommandRow,
    NotificationRow,
)
from xymphony_api.claims.service import ClaimService, digest
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.job_models import JobRow


class LinkRequest(Contract):
    channel: Literal["sms", "whatsapp"]
    expected_claim_revision: int = Field(strict=True, ge=1)
    reason: str = Field(min_length=1, max_length=200)
    consent_reference: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")


class Revoke(Contract):
    reason: str = Field(min_length=1, max_length=200)


def grant_view(grant: AccessGrantRow) -> dict[str, Any]:
    return dict(
        grant_id=str(grant.id),
        generation=grant.generation,
        expires_at=grant.expires_at.isoformat(),
        revoked=grant.revoked_at is not None,
        exchanged=grant.consumed_at is not None,
    )


def notification_view(row: NotificationRow) -> dict[str, Any]:
    return dict(
        notification_id=str(row.id),
        grant_id=str(row.grant_id),
        channel=row.channel,
        state=row.state,
        error_code=row.error_code,
        created_at=row.created_at.isoformat(),
    )


def budget(
    sql: Session,
    settings: MessagingSettings,
    destination: str,
    channel: str,
    *,
    reserve: bool = True,
) -> None:
    sql.execute(text("SELECT pg_advisory_xact_lock(6142357)"))
    now = sql.execute(select(func.clock_timestamp())).scalar_one()
    rows = sql.scalars(
        select(NotificationRow).where(
            NotificationRow.created_at >= func.date_trunc("day", func.clock_timestamp())
        )
    ).all()
    extra = settings.messaging_reserve_microunits if reserve else 0
    if sum(
        r.reserve_microunits for r in rows
    ) + extra > settings.messaging_daily_budget_microunits or sum(
        r.reserve_microunits for r in rows if r.channel == channel
    ) + extra > settings.messaging_channel_budget_microunits.get(channel, 0):
        raise AppError(
            code="messaging_budget_exceeded", message="Delivery budget reached", status_code=429
        )
    recent = sql.scalar(
        select(NotificationRow.id)
        .where(
            NotificationRow.destination == destination,
            NotificationRow.created_at
            > now - timedelta(seconds=settings.messaging_cooldown_seconds),
        )
        .limit(1)
    )
    if reserve and recent is not None:
        raise AppError(
            code="messaging_cooldown",
            message="Wait before requesting another link",
            status_code=429,
        )


class NotificationService:
    def __init__(
        self, sql: Session, project_id: UUID, actor: UUID, settings: MessagingSettings | None = None
    ):
        self.sql, self.claims, self.actor = sql, ClaimService(sql, project_id, actor), actor
        self.settings = settings or MessagingSettings()

    def grant(self, claim_id: UUID, grant_id: UUID) -> AccessGrantRow:
        row = self.sql.scalar(
            select(AccessGrantRow)
            .where(
                AccessGrantRow.id == grant_id,
                AccessGrantRow.claim_id == claim_id,
                AccessGrantRow.project_id == self.claims.repo.project_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFoundError("Access grant not found")
        return row

    def command(
        self, claim_id: UUID, key: str, action: str, body: Contract, grant_id: UUID | None
    ) -> tuple[str, AccessGrantRow | None]:
        if not 1 <= len(key) <= 128 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise AppError(
                code="claim_invalid_idempotency_key", message="Invalid request key", status_code=422
            )
        fingerprint = digest(
            dict(
                actor=str(self.actor),
                claim=str(claim_id),
                grant=str(grant_id),
                action=action,
                body=body.model_dump(mode="json"),
            )
        )
        old = self.sql.scalar(
            select(NotificationCommandRow).where(
                NotificationCommandRow.project_id == self.claims.repo.project_id,
                NotificationCommandRow.request_key == key,
            )
        )
        if old:
            if old.input_hash != fingerprint:
                raise AppError(
                    code="claim_idempotency_conflict",
                    message="Request key already used",
                    status_code=409,
                )
            return fingerprint, self.grant(claim_id, old.grant_id)
        return fingerprint, None

    def create(
        self, claim_id: UUID, body: LinkRequest, key: str, old_id: UUID | None = None
    ) -> dict[str, Any]:
        organization, _ = self.claims.repo.authorize(write=True)
        claim = self.claims.repo.claim(claim_id, lock=True)
        fingerprint, replay = self.command(
            claim_id, key, "resend" if old_id else "create", body, old_id
        )
        if replay:
            notification = self.sql.scalar(
                select(NotificationRow)
                .where(NotificationRow.grant_id == replay.id)
                .order_by(NotificationRow.created_at.desc())
                .limit(1)
            )
            return {
                **grant_view(replay),
                "notification": notification_view(notification) if notification else None,
            }
        if claim.revision != body.expected_claim_revision:
            self.claims._conflict(claim)
        old = self.grant(claim_id, old_id) if old_id else None
        if old and self.sql.scalar(
            select(AccessGrantRow.id).where(AccessGrantRow.replaces_grant_id == old.id)
        ):
            raise AppError(
                code="claim_grant_superseded",
                message="Select the latest grant before resending",
                status_code=409,
            )
        self.settings.policy(claim.contact_phone, body.channel)
        budget(self.sql, self.settings, claim.contact_phone, body.channel)
        if old:
            self._revoke(old)
        token = secrets.token_urlsafe(32)
        access = AccessSettings()
        access.require()
        now = utcnow()
        grant = AccessGrantRow(
            id=uuid4(),
            replaces_grant_id=old.id if old else None,
            project_id=claim.project_id,
            claim_id=claim.id,
            generation=(old.generation + 1 if old else 1),
            token_hash=secret_digest(token),
            issued_by=self.actor,
            expires_at=now + timedelta(seconds=access.customer_link_seconds),
        )
        self.sql.add(grant)
        self.sql.flush()
        row = NotificationRow(
            id=uuid4(),
            project_id=claim.project_id,
            claim_id=claim.id,
            grant_id=grant.id,
            generation=grant.generation,
            actor_id=self.actor,
            request_key=key,
            input_hash=fingerprint,
            destination=claim.contact_phone,
            channel=body.channel,
            reason=body.reason,
            consent_reference=body.consent_reference,
            state="queued",
            ciphertext=self.settings.cipher().encrypt(token.encode()).decode(),
            key_id=self.settings.messaging_key_id,
            reserve_microunits=self.settings.messaging_reserve_microunits,
        )
        self.sql.add(row)
        self.sql.add(
            NotificationCommandRow(
                project_id=claim.project_id,
                claim_id=claim.id,
                grant_id=grant.id,
                actor_id=self.actor,
                request_key=key,
                input_hash=fingerprint,
                action="resend" if old_id else "create",
                reason=body.reason,
            )
        )
        self.sql.add(
            JobRow(
                id=uuid4(),
                organization_id=organization,
                project_id=claim.project_id,
                kind="claim_notification",
                payload={"notification_id": str(row.id), "generation": grant.generation},
                max_attempts=3,
            )
        )
        self.sql.flush()
        return {**grant_view(grant), "notification": notification_view(row)}

    def _revoke(self, grant: AccessGrantRow) -> None:
        grant.revoked_at = utcnow()
        for session in self.sql.scalars(
            select(CustomerSessionRow).where(CustomerSessionRow.grant_id == grant.id)
        ):
            session.revoked_at = utcnow()
        for row in self.sql.scalars(
            select(NotificationRow).where(NotificationRow.grant_id == grant.id).with_for_update()
        ):
            row.ciphertext = None
            if row.state == "queued":
                intent = self.sql.scalar(
                    select(NotificationAttemptRow.id)
                    .where(NotificationAttemptRow.notification_id == row.id)
                    .limit(1)
                )
                row.state = "uncertain" if intent else "cancelled"
                if intent:
                    row.error_code = "messaging_revoked_during_dispatch"

    def revoke(self, claim_id: UUID, grant_id: UUID, body: Revoke, key: str) -> dict[str, Any]:
        self.claims.repo.authorize(write=True)
        self.claims.repo.claim(claim_id, lock=True)
        fingerprint, replay = self.command(claim_id, key, "revoke", body, grant_id)
        if replay:
            return grant_view(replay)
        grant = self.grant(claim_id, grant_id)
        self._revoke(grant)
        self.sql.add(
            NotificationCommandRow(
                project_id=grant.project_id,
                claim_id=claim_id,
                grant_id=grant.id,
                actor_id=self.actor,
                request_key=key,
                input_hash=fingerprint,
                action="revoke",
                reason=body.reason,
            )
        )
        self.sql.flush()
        return grant_view(grant)
