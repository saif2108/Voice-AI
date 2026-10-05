"""Minimal runtime worker entrypoint — full voice agent via RuntimeMediaBridge."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from uuid import UUID

from dotenv import load_dotenv
from sqlalchemy import select

from xymphony_api.config import Settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import SessionRow
from xymphony_contracts.enums import SessionStatus
from xymphony_contracts.media_transport import (
    MediaTransportConfig,
    TransportConnectionState,
    TransportParticipantEvent,
    TransportParticipantEventKind,
)
from xymphony_realtime import LiveKitCredentials, LiveKitMediaTransport, mint_participant_token
from xymphony_runtime import RuntimeWorkerSession
from xymphony_runtime_worker.bootstrap import build_voice_worker_from_db

load_dotenv()
logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Xymphony realtime voice worker")
    parser.add_argument("--room", default=os.getenv("LIVEKIT_ROOM"))
    parser.add_argument(
        "--identity",
        default=os.getenv("LIVEKIT_WORKER_IDENTITY", "xymphony-worker"),
    )
    parser.add_argument("--session-id", default=os.getenv("XYMPHONY_SESSION_ID"))
    parser.add_argument(
        "--serve", action="store_true", help="Run workers for requested voice sessions"
    )
    return parser


def load_credentials() -> LiveKitCredentials:
    url = os.getenv("LIVEKIT_URL")
    api_key = os.getenv("LIVEKIT_API_KEY")
    api_secret = os.getenv("LIVEKIT_API_SECRET")
    missing = [
        name
        for name, value in [
            ("LIVEKIT_URL", url),
            ("LIVEKIT_API_KEY", api_key),
            ("LIVEKIT_API_SECRET", api_secret),
        ]
        if not value
    ]
    if missing:
        raise SystemExit(f"Missing required environment variables: {', '.join(missing)}")
    assert url is not None and api_key is not None and api_secret is not None
    return LiveKitCredentials(url=url, api_key=api_key, api_secret=api_secret)


def build_transport_config(*, room: str, identity: str) -> MediaTransportConfig:
    credentials = load_credentials()
    participant = mint_participant_token(
        credentials,
        room_name=room,
        identity=identity,
        name=identity,
    )
    return MediaTransportConfig(
        url=participant.url,
        room_name=participant.room_name,
        participant_identity=participant.identity,
        token=participant.token,
    )


def parse_session_id(raw: str | None) -> UUID:
    if not raw:
        raise SystemExit("XYMPHONY_SESSION_ID (or --session-id) is required")
    try:
        return UUID(raw)
    except ValueError as exc:
        raise SystemExit(f"Invalid session id: {raw}") from exc


async def run_worker(
    *, room: str | None, identity: str, session_id: UUID, idle_seconds: float | None = None
) -> None:
    settings = Settings()
    factory = get_session_factory(settings)
    sql = factory()
    try:
        transport = LiveKitMediaTransport()
        components = build_voice_worker_from_db(sql, session_id, transport=transport)
        resolved_room = room or components.session.livekit_room or "xymphony-dev"
        config = build_transport_config(room=resolved_room, identity=identity)
        worker = RuntimeWorkerSession(components.bridge)
        idle_task: asyncio.Task[None] | None = None
        participants: set[str] = set()

        def arm_idle_timer() -> None:
            nonlocal idle_task
            if idle_seconds is None or participants:
                return
            if idle_task is not None:
                idle_task.cancel()

            async def stop_if_idle() -> None:
                await asyncio.sleep(idle_seconds)
                if not participants:
                    logger.info("voice_worker_idle", extra={"session_id": str(session_id)})
                    await worker.shutdown()

            idle_task = asyncio.create_task(stop_if_idle())

        def on_connection_state(state: TransportConnectionState) -> None:
            if state == TransportConnectionState.CONNECTED:
                arm_idle_timer()

        def on_participant(event: TransportParticipantEvent) -> None:
            nonlocal idle_task
            kind = event.kind
            participant_identity = event.identity
            if kind == TransportParticipantEventKind.CONNECTED:
                participants.add(participant_identity)
                if idle_task is not None:
                    idle_task.cancel()
                    idle_task = None
            elif kind == TransportParticipantEventKind.LEFT:
                participants.discard(participant_identity)
                arm_idle_timer()

        transport.on_connection_state(on_connection_state)
        transport.on_participant_event(on_participant)
        logger.info(
            "worker_starting",
            extra={
                "session_id": str(session_id),
                "room": resolved_room,
                "identity": identity,
                "agent_version_id": str(components.agent_version.id),
            },
        )
        try:
            await worker.run(config)
        finally:
            if idle_task is not None:
                idle_task.cancel()
        sql.commit()
    except Exception:
        sql.rollback()
        raise
    finally:
        sql.close()
    logger.info(
        "worker_stopped",
        extra={"session_id": str(session_id)},
    )


def pending_voice_sessions() -> list[tuple[UUID, str]]:
    factory = get_session_factory(Settings())
    with factory() as sql:
        rows = sql.execute(
            select(SessionRow.id, SessionRow.livekit_room).where(
                SessionRow.livekit_room.is_not(None),
                SessionRow.status.in_(
                    [SessionStatus.INITIALIZING.value, SessionStatus.ACTIVE.value]
                ),
            )
        ).all()
    return [(session_id, room) for session_id, room in rows if room]


def mark_worker_failed(session_id: UUID) -> None:
    factory = get_session_factory(Settings())
    with factory.begin() as sql:
        row = sql.get(SessionRow, session_id)
        if row is not None and row.status not in {
            SessionStatus.COMPLETED.value,
            SessionStatus.TERMINATED.value,
        }:
            from datetime import UTC, datetime

            row.status = SessionStatus.FAILED.value
            row.error_code = "voice_worker_failed"
            row.ended_at = datetime.now(UTC)


async def serve_voice_sessions(*, poll_seconds: float = 2.0, idle_seconds: float = 120.0) -> None:
    """Dispatch one runtime worker for each session requesting voice."""
    tasks: dict[UUID, asyncio.Task[None]] = {}
    completed: set[UUID] = set()
    try:
        while True:
            for session_id, task in list(tasks.items()):
                if not task.done():
                    continue
                del tasks[session_id]
                completed.add(session_id)
                try:
                    task.result()
                except Exception:
                    logger.exception("voice_worker_failed", extra={"session_id": str(session_id)})
                    mark_worker_failed(session_id)

            for session_id, room in pending_voice_sessions():
                if session_id in tasks or session_id in completed:
                    continue
                tasks[session_id] = asyncio.create_task(
                    run_worker(
                        room=room,
                        identity=f"xymphony-worker-{session_id.hex[:12]}",
                        session_id=session_id,
                        idle_seconds=idle_seconds,
                    ),
                    name=f"voice-{session_id}",
                )
                logger.info("voice_worker_dispatched", extra={"session_id": str(session_id)})
            await asyncio.sleep(poll_seconds)
    finally:
        for task in tasks.values():
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(), return_exceptions=True)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    args = build_parser().parse_args()
    if args.serve:
        asyncio.run(serve_voice_sessions())
        return
    session_id = parse_session_id(args.session_id)
    asyncio.run(run_worker(room=args.room, identity=args.identity, session_id=session_id))


if __name__ == "__main__":
    main()
