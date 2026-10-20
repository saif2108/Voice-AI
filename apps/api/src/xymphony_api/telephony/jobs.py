import asyncio

import aiohttp
from livekit import api
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.config import get_settings
from xymphony_api.job_models import JobRow
from xymphony_api.telephony.config import TelephonySettings
from xymphony_api.telephony.orchestration import CallOrchestrator
from xymphony_realtime.livekit_sip import LiveKitSIPProvider


def recover_jobs(factory: sessionmaker[Session]) -> None:
    """Recreate lost/exhausted monitoring, never an external dial itself."""
    from sqlalchemy import String, select

    from xymphony_api.telephony.contracts import TERMINAL
    from xymphony_api.telephony.models import CallRequestRow
    from xymphony_api.telephony.service import enqueue

    with factory.begin() as sql:
        pending = (
            select(JobRow.id)
            .where(
                JobRow.kind == "claim_call",
                JobRow.status.in_(["queued", "running"]),
                JobRow.payload["request_id"].astext == CallRequestRow.id.cast(String),
                JobRow.payload["generation"].astext == CallRequestRow.generation.cast(String),
            )
            .exists()
        )
        requests = sql.scalars(
            select(CallRequestRow)
            .where(
                CallRequestRow.state.not_in(TERMINAL),
                ~pending,
            )
            .order_by(CallRequestRow.created_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for request in requests:
            exists = sql.scalar(
                select(JobRow.id)
                .where(
                    JobRow.kind == "claim_call",
                    JobRow.status.in_(["queued", "running"]),
                    JobRow.payload["request_id"].astext == str(request.id),
                    JobRow.payload["generation"].astext == str(request.generation),
                )
                .limit(1)
            )
            if exists is None:
                enqueue(sql, request, request.scheduled_at)


async def execute_call(factory: sessionmaker[Session], job: JobRow) -> None:
    base, config = get_settings(), TelephonySettings()
    orchestrator = CallOrchestrator(factory, config, base)
    # Preparation and disabled-config failures require no network client.
    work = await asyncio.to_thread(orchestrator.prepare, job)
    if work is None:
        return
    from xymphony_realtime.telephony import DialFailure

    if not base.livekit_configured:
        await asyncio.to_thread(
            orchestrator.settle, job, work, None, DialFailure("sip_credentials_unavailable")
        )
        return
    client = api.LiveKitAPI(
        base.livekit_url,
        base.livekit_api_key,
        base.livekit_api_secret,
        timeout=aiohttp.ClientTimeout(total=config.telephony_ring_seconds + 10),
        failover=False,
    )
    provider = LiveKitSIPProvider(
        client,
        trunk_id=config.telephony_trunk_id.get_secret_value() if config.telephony_trunk_id else "",
        caller_id=config.telephony_caller_id.get_secret_value()
        if config.telephony_caller_id
        else "",
        ring_seconds=config.telephony_ring_seconds,
        max_duration_seconds=config.telephony_max_duration_seconds,
    )
    try:
        await orchestrator.perform(job, work, provider)
    finally:
        await client.aclose()
