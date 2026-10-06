"""Minimal runtime worker entrypoint — full voice agent via RuntimeMediaBridge."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from datetime import UTC, datetime
from uuid import UUID, uuid4

from dotenv import load_dotenv
from sqlalchemy import select

from xymphony_api.config import Settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import SessionRow, WorkerAssignmentRow, WorkflowRunRow
from xymphony_api.repositories import AgentVersionKnowledgeBaseRepository
from xymphony_api.text_turn import _embedding_provider
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_contracts.enums import SessionStatus
from xymphony_contracts.media_transport import (
    MediaTransportConfig,
    TransportConnectionState,
    TransportParticipantEvent,
    TransportParticipantEventKind,
)
from xymphony_realtime import LiveKitCredentials, LiveKitMediaTransport, mint_participant_token
from xymphony_runtime.channels import LiveKitVoiceChannelAdapter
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
    coordinator = WorkerCoordinator(factory)
    worker_id: UUID | None = None
    sql = factory()
    try:
        assigned_session = sql.get(SessionRow, session_id)
        if assigned_session is None:
            raise ValueError("Session not found")
        if AgentVersionKnowledgeBaseRepository(sql).list_for_version(
            agent_version_id=assigned_session.agent_version_id
        ):
            # Model initialization must not block the dispatcher or consume
            # the 15-second assignment lease before heartbeat can start.
            await asyncio.wait_for(asyncio.to_thread(_embedding_provider), timeout=45)
        worker_id = coordinator.register(
            organization_id=assigned_session.organization_id,
            project_id=assigned_session.project_id,
            identity=f"{identity}-{uuid4().hex[:8]}",
        )
        if not coordinator.claim(worker_id, session_id):
            logger.info("voice_session_already_claimed", extra={"session_id": str(session_id)})
            return
        transport = LiveKitMediaTransport()
        components = build_voice_worker_from_db(sql, session_id, transport=transport)
        resolved_room = room or components.session.livekit_room or "xymphony-dev"
        config = build_transport_config(room=resolved_room, identity=identity)
        worker = LiveKitVoiceChannelAdapter(components.bridge)
        idle_task: asyncio.Task[None] | None = None
        assignment_task: asyncio.Task[None] | None = None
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

        async def watch_assignment() -> None:
            while True:
                await asyncio.sleep(5)
                assert worker_id is not None
                if not await asyncio.to_thread(coordinator.heartbeat, worker_id, session_id):
                    await worker.shutdown()
                    return
                with factory() as check_sql:
                    assigned = check_sql.get(SessionRow, session_id)
                    if (
                        assigned is None
                        or assigned.livekit_room != resolved_room
                        or assigned.status
                        in {
                            SessionStatus.PAUSED.value,
                            SessionStatus.COMPLETED.value,
                            SessionStatus.FAILED.value,
                            SessionStatus.TERMINATED.value,
                        }
                    ):
                        await worker.shutdown()
                        return

        assignment_task = asyncio.create_task(watch_assignment())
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
            if assignment_task is not None:
                assignment_task.cancel()
                await asyncio.gather(assignment_task, return_exceptions=True)
            current = sql.get(SessionRow, session_id, populate_existing=True)
            if (
                current is not None
                and current.livekit_room == resolved_room
                and worker_id is not None
                and coordinator.owns(worker_id, session_id)
            ):
                current.livekit_room = None
                if current.status in {SessionStatus.ACTIVE.value, SessionStatus.INITIALIZING.value}:
                    current.status = SessionStatus.PAUSED.value
                current.updated_at = datetime.now(UTC)
        sql.commit()
    except Exception:
        sql.rollback()
        raise
    finally:
        sql.close()
        if worker_id is not None:
            coordinator.release(worker_id, session_id)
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
                ~select(WorkerAssignmentRow.session_id).where(
                    WorkerAssignmentRow.session_id == SessionRow.id,
                    WorkerAssignmentRow.lease_expires_at > datetime.now(UTC),
                ).exists(),
            )
        ).all()
    return [(session_id, room) for session_id, room in rows if room]


def mark_worker_failed(session_id: UUID, room: str) -> None:
    factory = get_session_factory(Settings())
    with factory.begin() as sql:
        active_owner = sql.scalar(
            select(WorkerAssignmentRow.worker_id).where(
                WorkerAssignmentRow.session_id == session_id,
                WorkerAssignmentRow.lease_expires_at > datetime.now(UTC),
            )
        )
        if active_owner is not None:
            return
        row = sql.get(SessionRow, session_id, with_for_update=True)
        if (
            row is not None
            and row.livekit_room == room
            and row.status
            not in {
                SessionStatus.COMPLETED.value,
                SessionStatus.TERMINATED.value,
            }
        ):
            row.status = SessionStatus.PAUSED.value
            row.error_code = "voice_worker_failed"
            row.livekit_room = None
            row.updated_at = datetime.now(UTC)
            for run in sql.scalars(
                select(WorkflowRunRow)
                .where(
                    WorkflowRunRow.session_id == session_id,
                    WorkflowRunRow.status == "running",
                )
                .with_for_update()
            ):
                # The last node may have run before the worker died. Do not
                # replay a potentially side-effecting tool without proof.
                run.status = "failed"
                run.error_code = "voice_worker_failed"
                run.ended_at = row.updated_at
                run.updated_at = row.updated_at


async def serve_voice_sessions(*, poll_seconds: float = 2.0, idle_seconds: float = 120.0) -> None:
    """Dispatch one runtime worker for each session requesting voice."""
    tasks: dict[UUID, asyncio.Task[None]] = {}
    completed: dict[UUID, str] = {}
    rooms: dict[UUID, str] = {}
    try:
        while True:
            for session_id, task in list(tasks.items()):
                if not task.done():
                    continue
                del tasks[session_id]
                room = rooms.pop(session_id)
                completed[session_id] = room
                try:
                    task.result()
                except Exception:
                    logger.exception("voice_worker_failed", extra={"session_id": str(session_id)})
                    mark_worker_failed(session_id, room)

            for session_id, room in pending_voice_sessions():
                if session_id in tasks or completed.get(session_id) == room:
                    continue
                rooms[session_id] = room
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
