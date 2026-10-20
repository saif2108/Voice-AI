"""Bounded SSE; every poll releases its database session before yielding."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from time import monotonic
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import ClaimConnectionRow, ClaimEventRow
from xymphony_api.claims.customer_access import authenticate
from xymphony_api.claims.events import watermark
from xymphony_api.claims.repository import ClaimRepository
from xymphony_api.errors import AppError


def read_events(sql: Session, claim_id: UUID, cursor: int) -> tuple[bool, list[dict[str, object]]]:
    sql.execute(
        delete(ClaimEventRow).where(
            ClaimEventRow.claim_id == claim_id,
            ClaimEventRow.created_at
            < func.clock_timestamp()
            - timedelta(seconds=AccessSettings().claim_event_retention_seconds),
        )
    )
    head = watermark(sql, claim_id)
    oldest = sql.scalar(
        select(func.min(ClaimEventRow.sequence)).where(ClaimEventRow.claim_id == claim_id)
    )
    if cursor > head or (cursor < head and (oldest is None or cursor < oldest - 1)):
        return True, []
    rows = sql.scalars(
        select(ClaimEventRow)
        .where(ClaimEventRow.claim_id == claim_id, ClaimEventRow.sequence > cursor)
        .order_by(ClaimEventRow.sequence)
        .limit(100)
    ).all()
    return False, [r.payload for r in rows]


def authorize(
    sql: Session, claim_id: UUID, project_id: UUID, actor_id: UUID | None, secret: str | None
) -> str:
    if secret is not None:
        customer = authenticate(sql, secret)
        if customer.claim_id != claim_id or customer.project_id != project_id:
            raise AppError(
                code="customer_access_invalid", message="Access unavailable", status_code=401
            )
        return "customer:" + str(customer.id)
    repo = ClaimRepository(sql, project_id, actor_id)
    repo.authorize()
    repo.claim(claim_id)
    return "staff:" + str(actor_id)


def reserve(
    factory: sessionmaker[Session],
    settings: AccessSettings,
    claim_id: UUID,
    project_id: UUID,
    actor_id: UUID | None,
    secret: str | None,
) -> UUID:
    with factory.begin() as sql:
        principal = authorize(sql, claim_id, project_id, actor_id, secret)
        # Transaction advisory lock makes this connection cap multi-process safe.
        sql.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": principal}
        )
        now = sql.execute(select(func.clock_timestamp())).scalar_one()
        sql.execute(delete(ClaimConnectionRow).where(ClaimConnectionRow.expires_at <= now))
        count = (
            sql.scalar(
                select(func.count())
                .select_from(ClaimConnectionRow)
                .where(ClaimConnectionRow.principal == principal)
            )
            or 0
        )
        if count >= settings.claim_stream_connections:
            raise AppError(
                code="claim_stream_limit",
                message="Too many live claim connections",
                status_code=429,
            )
        connection_id = uuid4()
        sql.add(
            ClaimConnectionRow(
                id=connection_id,
                principal=principal,
                expires_at=now + timedelta(seconds=settings.claim_stream_seconds + 10),
            )
        )
        return connection_id


async def stream(
    factory: sessionmaker[Session],
    settings: AccessSettings,
    connection_id: UUID,
    claim_id: UUID,
    project_id: UUID,
    cursor: int,
    actor_id: UUID | None = None,
    secret: str | None = None,
) -> AsyncIterator[str]:
    started = monotonic()
    try:
        while monotonic() - started < settings.claim_stream_seconds:

            def poll(base: int = cursor) -> tuple[bool, list[dict[str, object]]]:
                with factory.begin() as sql:
                    authorize(sql, claim_id, project_id, actor_id, secret)
                    return read_events(sql, claim_id, base)

            try:
                reset, events = await asyncio.to_thread(poll)
            except AppError:
                yield "event: access-expired\ndata: {}\n\n"
                return
            if reset:
                yield "event: resync\ndata: {}\n\n"
                return
            for event in events:
                cursor = int(str(event["sequence"]))
                yield f"id: {cursor}\nevent: claim\ndata: {json.dumps(event)}\n\n"
            yield ": heartbeat\n\n"
            await asyncio.sleep(settings.claim_stream_poll_seconds)
    finally:

        def release() -> None:
            with factory.begin() as sql:
                sql.execute(
                    delete(ClaimConnectionRow).where(ClaimConnectionRow.id == connection_id)
                )

        await asyncio.shield(asyncio.to_thread(release))
