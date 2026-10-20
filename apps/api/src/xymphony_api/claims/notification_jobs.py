"""Fenced dispatch intent, ambiguity preservation and callback reconciliation."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import String, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import AccessGrantRow, ClaimEventRow, CustomerRateRow
from xymphony_api.claims.messaging import (
    Message,
    MessagingProvider,
    MessagingSettings,
    SendFailure,
    TwilioMessaging,
    decrypt,
    normalized,
)
from xymphony_api.claims.notification_models import (
    NotificationAttemptRow,
    NotificationEventRow,
    NotificationRow,
)
from xymphony_api.claims.notifications import budget
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.claims.service import digest
from xymphony_api.errors import AppError
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger

TERMINAL = {"delivered", "read", "failed", "cancelled"}


def advance(row: NotificationRow, attempt: NotificationAttemptRow, state: str) -> None:
    ranks = {
        "intent": 0,
        "uncertain": 0,
        "queued": 0,
        "accepted": 1,
        "sent": 2,
        "failed": 3,
        "delivered": 4,
        "read": 5,
    }
    if ranks.get(state, -1) >= ranks.get(attempt.state, 0):
        attempt.state = state
        if row.state != "cancelled":
            row.state = state
    if state in {"accepted", "sent", "delivered", "read", "uncertain", "failed"}:
        row.ciphertext = None


def callback(sql: Session, attempt_id: UUID, parameters: dict[str, str], account: str) -> None:
    # Lock the notification before its attempt, matching settlement.
    hint = sql.get(NotificationAttemptRow, attempt_id)
    if hint is None:
        return
    row = sql.get(NotificationRow, hint.notification_id, with_for_update=True)
    attempt = sql.get(NotificationAttemptRow, attempt_id, with_for_update=True)
    assert row and attempt
    message_id = parameters.get("MessageSid", "")
    if (
        attempt.provider_account != account
        or not message_id.startswith("SM")
        or len(message_id) > 128
        or (attempt.provider_id and attempt.provider_id != message_id)
    ):
        raise AppError(
            code="messaging_callback_scope", message="Invalid message correlation", status_code=422
        )
    state = normalized(parameters.get("MessageStatus", ""))
    event_id = digest(
        dict(
            attempt=str(attempt_id),
            sid=message_id,
            state=parameters.get("MessageStatus"),
            error=parameters.get("ErrorCode"),
        )
    )
    accepted = sql.scalar(
        insert(NotificationEventRow)
        .values(id=event_id, attempt_id=attempt.id, state=state)
        .on_conflict_do_nothing()
        .returning(NotificationEventRow.id)
    )
    if accepted:
        attempt.provider_id = message_id
        advance(row, attempt, state)
        if state == "failed" and attempt.state == "failed":
            row.error_code = attempt.error_code = "messaging_provider_delivery_failed"
        elif attempt.state in {"delivered", "read"}:
            row.error_code = None


async def execute_notification(
    factory: sessionmaker[Session],
    job: JobRow,
    provider: MessagingProvider | None = None,
    settings: MessagingSettings | None = None,
) -> None:
    config = settings or MessagingSettings()

    def prepare() -> tuple[UUID, Message | None, str | None] | None:
        with factory.begin() as sql:
            owned = JobLedger.assert_owner(sql, job)
            row = sql.get(NotificationRow, UUID(job.payload["notification_id"]))
            if row is None:
                owned.status = "completed"
                return None
            if row.project_id != job.project_id:
                raise AppError(
                    code="messaging_job_scope",
                    message="Invalid delivery job scope",
                    status_code=403,
                )
            # Delivery evidence is historical state, not authority to send.
            # Finish terminal records before checking whether the initiating
            # staff member may still initiate a new outbound operation.
            if row.state in TERMINAL:
                owned.status = "completed"
                return None
            try:
                organization, _ = ClaimRepository(sql, row.project_id, row.actor_id).authorize(
                    write=True
                )
            except AppError:
                row = sql.get(NotificationRow, row.id, with_for_update=True, populate_existing=True)
                assert row is not None
                row.ciphertext = None
                row.error_code = "messaging_authority_revoked"
                row.state = "failed" if row.state == "queued" else "uncertain"
                owned.status = "completed"
                return None
            if row.project_id != job.project_id or organization != job.organization_id:
                raise AppError(
                    code="messaging_job_scope",
                    message="Invalid delivery job scope",
                    status_code=403,
                )
            grant = sql.get(AccessGrantRow, row.grant_id, with_for_update=True)
            row = sql.get(NotificationRow, row.id, with_for_update=True, populate_existing=True)
            assert row is not None
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            attempts = sql.scalars(
                select(NotificationAttemptRow)
                .where(NotificationAttemptRow.notification_id == row.id)
                .order_by(NotificationAttemptRow.number)
            ).all()
            last = attempts[-1] if attempts else None
            if last and last.state not in {"retry_rejected"}:
                if not last.provider_id:
                    advance(row, last, "uncertain")
                if now >= last.intent_at + timedelta(seconds=config.messaging_delivery_seconds):
                    row.error_code = "messaging_delivery_unverified"
                    owned.status = "completed"
                    return None
                return last.id, None, last.provider_id
            if (
                grant is None
                or grant.revoked_at
                or grant.expires_at <= now
                or grant.generation != job.payload["generation"]
                or row.generation != grant.generation
                or not row.ciphertext
            ):
                row.state, row.ciphertext = "cancelled", None
                owned.status = "completed"
                return None
            try:
                config.policy(row.destination, row.channel)
                budget(sql, config, row.destination, row.channel, reserve=False)
                if provider is None:
                    config.live()
                token = decrypt(config, row.ciphertext, row.key_id)
            except (AppError, SendFailure):
                row.state, row.error_code, row.ciphertext = (
                    "failed",
                    "messaging_configuration_or_policy",
                    None,
                )
                owned.status = "completed"
                return None
            if len(attempts) >= config.messaging_max_attempts:
                row.state, row.error_code, row.ciphertext = (
                    "failed",
                    "messaging_attempt_limit",
                    None,
                )
                owned.status = "completed"
                return None
            account = (
                config.twilio_account_sid.get_secret_value()
                if config.twilio_account_sid
                else "mock"
            )
            attempt = NotificationAttemptRow(
                id=uuid4(),
                notification_id=row.id,
                project_id=row.project_id,
                claim_id=row.claim_id,
                number=len(attempts) + 1,
                provider_account=account,
                state="intent",
            )
            sql.add(attempt)
            sql.flush()
            url = (
                AccessSettings().customer_public_origin.rstrip("/")
                + "/claims/access#token="
                + token
            )
            return attempt.id, Message(row.destination, row.channel, url, str(attempt.id)), None

    work = await asyncio.to_thread(prepare)
    if work is None:
        return
    attempt_id, message, provider_id = work
    result_id, state, failure = None, "uncertain", None
    try:
        adapter = provider or TwilioMessaging(config)
        if message:
            # Revalidate ownership and revocation immediately before network I/O.
            def preflight() -> None:
                with factory.begin() as sql:
                    JobLedger.assert_owner(sql, job)
                    row = sql.get(NotificationRow, UUID(job.payload["notification_id"]))
                    assert row is not None
                    ClaimRepository(sql, row.project_id, row.actor_id).authorize(write=True)
                    grant = sql.get(AccessGrantRow, row.grant_id, with_for_update=True)
                    if (
                        not grant
                        or grant.revoked_at
                        or grant.expires_at
                        <= sql.execute(select(func.clock_timestamp())).scalar_one()
                    ):
                        raise SendFailure("messaging_grant_revoked")

            await asyncio.to_thread(preflight)
            result = await adapter.send(message)
            result_id, state = result.message_id, result.state
        elif provider_id:
            state = await adapter.lookup(provider_id)
    except SendFailure as exc:
        failure = exc
        state = "uncertain" if exc.uncertain else "failed"
    except Exception:
        # An exception after intent cannot establish that nothing was submitted.
        state = "uncertain"

    def settle() -> None:
        with factory.begin() as sql:
            owned = JobLedger.assert_owner(sql, job)
            row = sql.get(
                NotificationRow, UUID(job.payload["notification_id"]), with_for_update=True
            )
            attempt = sql.get(NotificationAttemptRow, attempt_id, with_for_update=True)
            assert row is not None and attempt is not None
            if result_id:
                if attempt.provider_id and attempt.provider_id != result_id:
                    raise ValueError("Provider response correlation mismatch")
                attempt.provider_id = result_id
            if (
                failure
                and failure.retryable
                and attempt.number < config.messaging_max_attempts
                and attempt.state == "intent"
            ):
                attempt.state, attempt.error_code = "retry_rejected", failure.code
            else:
                advance(row, attempt, state)
                if failure and attempt.state in {"failed", "uncertain"}:
                    row.error_code = failure.code
                elif attempt.state in {"delivered", "read"}:
                    row.error_code = None
            owned.status = "completed" if row.state in TERMINAL else "queued"
            owned.attempt = 0
            owned.lease_expires_at = None
            owned.available_at = sql.execute(
                select(func.clock_timestamp())
            ).scalar_one() + timedelta(seconds=30)

    await asyncio.to_thread(settle)


def recover_notifications(factory: sessionmaker[Session]) -> None:
    with factory.begin() as sql:
        old_events = (
            select(ClaimEventRow.id)
            .where(
                ClaimEventRow.created_at
                < func.clock_timestamp()
                - timedelta(seconds=AccessSettings().claim_event_retention_seconds)
            )
            .order_by(ClaimEventRow.created_at)
            .limit(5000)
        )
        sql.execute(delete(ClaimEventRow).where(ClaimEventRow.id.in_(old_events)))
        old_rates = (
            select(CustomerRateRow.bucket)
            .where(CustomerRateRow.window < func.clock_timestamp() - timedelta(days=1))
            .limit(5000)
        )
        sql.execute(delete(CustomerRateRow).where(CustomerRateRow.bucket.in_(old_rates)))
        expired = select(AccessGrantRow.id).where(
            AccessGrantRow.expires_at <= func.clock_timestamp()
        )
        sql.execute(
            update(NotificationRow)
            .where(NotificationRow.grant_id.in_(expired), NotificationRow.ciphertext.is_not(None))
            .values(ciphertext=None)
        )
        pending = (
            select(JobRow.id)
            .where(
                JobRow.kind == "claim_notification",
                JobRow.status.in_(["queued", "running"]),
                JobRow.payload["notification_id"].astext == NotificationRow.id.cast(String),
            )
            .exists()
        )
        for row in sql.scalars(
            select(NotificationRow)
            .where(
                NotificationRow.state.not_in(TERMINAL),
                or_(
                    NotificationRow.error_code.is_(None),
                    NotificationRow.error_code.not_in(
                        ("messaging_delivery_unverified", "messaging_authority_revoked")
                    ),
                ),
                ~pending,
            )
            .limit(100)
            .with_for_update(skip_locked=True)
        ):
            # Recovery only recreates monitoring; a durable intent is never resent.
            from xymphony_api.models import ProjectRow

            project = sql.get(ProjectRow, row.project_id)
            assert project is not None
            sql.add(
                JobRow(
                    id=uuid4(),
                    organization_id=project.organization_id,
                    project_id=row.project_id,
                    kind="claim_notification",
                    payload={"notification_id": str(row.id), "generation": row.generation},
                    max_attempts=3,
                )
            )
