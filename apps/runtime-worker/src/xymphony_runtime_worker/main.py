"""Runtime worker entrypoint with supervised, fenced voice sessions."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
from datetime import UTC, datetime
from uuid import UUID, uuid4

from dotenv import load_dotenv
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.config import Settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import SessionRow, WorkerAssignmentRow, WorkflowRunRow
from xymphony_api.repositories import AgentVersionKnowledgeBaseRepository
from xymphony_api.text_turn import _embedding_provider
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_contracts.enums import EventType, SessionStatus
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
    *,
    room: str | None,
    identity: str,
    session_id: UUID,
    idle_seconds: float | None = None,
    process_id: UUID | None = None,
) -> None:
    settings = Settings()
    factory = get_session_factory(settings)
    coordinator = WorkerCoordinator(factory)
    worker_id: UUID | None = None
    generation: int | None = None
    sql = factory()
    try:
        assigned_session = sql.get(SessionRow, session_id)
        if assigned_session is None:
            raise ValueError("Session not found")
        has_knowledge = bool(
            AgentVersionKnowledgeBaseRepository(sql).list_for_version(
                agent_version_id=assigned_session.agent_version_id
            )
        )
        organization_id, project_id = assigned_session.organization_id, assigned_session.project_id
        sql.commit()
        if has_knowledge:
            # Model initialization must not block the dispatcher or consume
            # the 15-second assignment lease before heartbeat can start.
            await asyncio.wait_for(asyncio.to_thread(_embedding_provider), timeout=45)
        worker_id = coordinator.register(
            organization_id=organization_id,
            project_id=project_id,
            identity=f"{identity}-{uuid4().hex[:8]}",
            process_id=process_id,
            capacity=Settings().voice_worker_capacity,
        )
        if not coordinator.claim(worker_id, session_id):
            logger.info("voice_session_already_claimed", extra={"session_id": str(session_id)})
            return
        generation = coordinator.generation(worker_id, session_id)

        def guard(write_sql: SqlSession) -> None:
            assert worker_id is not None and generation is not None
            coordinator.assert_owner(write_sql, worker_id, session_id, generation)

        async def execution_guard() -> None:
            def verify() -> None:
                with factory.begin() as check_sql:
                    from xymphony_api.telephony.handoff import assert_ai_control
                    from xymphony_api.telephony.repository import lock_scope

                    lock_scope(check_sql, project_id)
                    guard(check_sql)
                    assert_ai_control(check_sql, session_id)

            await asyncio.to_thread(verify)

        transport = LiveKitMediaTransport()
        components = build_voice_worker_from_db(
            sql, session_id, transport=transport, guard=guard, execution_guard=execution_guard
        )
        # Bootstrap materializes contracts; runtime persistence uses scoped adapters.
        # Release its read transaction before connecting or waiting on media/providers.
        sql.commit()
        components.runtime.context.process_id = process_id
        components.runtime.context.worker_id = worker_id
        components.runtime.context.assignment_generation = generation
        resolved_room = room or components.session.livekit_room or "xymphony-dev"
        config = build_transport_config(room=resolved_room, identity=identity)
        from xymphony_api.telephony.readiness import acknowledge_ready, call_binding

        binding = (
            call_binding(sql, session_id)
            if components.session.channel.value == "telephony"
            else None
        )
        expected_identity = binding.participant if binding else None
        if components.session.channel.value == "telephony":
            if binding is None:
                raise ValueError("Telephone runtime has no call binding")
            transport.require_sip_participant(binding.participant, str(binding.id))

            async def media_ready() -> None:
                def ready() -> None:
                    assert worker_id is not None and generation is not None
                    with factory.begin() as ready_sql:
                        acknowledge_ready(
                            ready_sql, session_id, worker_id, generation, resolved_room
                        )

                await asyncio.to_thread(ready)

            transport.on_media_ready(media_ready)
        sql.commit()
        worker = LiveKitVoiceChannelAdapter(components.bridge)
        idle_task: asyncio.Task[None] | None = None
        assignment_task: asyncio.Task[None] | None = None
        greeting_task: asyncio.Task[None] | None = None
        fatal_call_error = asyncio.Event()
        if expected_identity is not None:
            components.runtime.on_event(
                lambda event: fatal_call_error.set() if event.type == EventType.ERROR else None
            )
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
            if expected_identity is not None and event.identity != expected_identity:
                return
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
            nonlocal greeting_task
            while True:
                await asyncio.sleep(5)
                assert worker_id is not None
                from xymphony_api.telephony.handoff_jobs import yield_requested

                with factory() as handoff_sql:
                    handing_off = yield_requested(handoff_sql, session_id)
                if handing_off:
                    await worker.shutdown()
                    return
                if fatal_call_error.is_set():
                    from xymphony_api.telephony.readiness import runtime_failed

                    def fail_call() -> None:
                        assert worker_id is not None and generation is not None
                        with factory.begin() as failure_sql:
                            runtime_failed(failure_sql, session_id, worker_id, generation)

                    await asyncio.to_thread(fail_call)
                    await worker.shutdown()
                    return
                if not await asyncio.to_thread(
                    coordinator.heartbeat, worker_id, session_id, generation
                ):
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
                if expected_identity and greeting_task is None and not components.runtime.turns:
                    participant = transport.room.remote_participants.get(expected_identity)
                    if participant and transport.accepts_participant(participant):
                        from xymphony_api.telephony.readiness import claim_greeting

                        def reserve_greeting() -> bool:
                            assert worker_id is not None and generation is not None
                            with factory.begin() as greeting_sql:
                                return claim_greeting(
                                    greeting_sql, session_id, worker_id, generation
                                )

                        if await asyncio.to_thread(reserve_greeting):
                            greeting_task = asyncio.create_task(
                                components.bridge.announce(
                                    "Hello. I am the automated claims intake assistant. "
                                    "I can collect information for operator review, but cannot "
                                    "approve a claim. Can you describe what happened?"
                                )
                            )
                if greeting_task is not None and greeting_task.done():
                    greeting_task.result()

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
            session_task = asyncio.create_task(worker.run(config))
            done, _ = await asyncio.wait(
                {session_task, assignment_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if assignment_task in done:
                await asyncio.wait_for(worker.shutdown(), timeout=10)
                assignment_task.result()
                await asyncio.wait_for(session_task, timeout=10)
            else:
                session_task.result()
        finally:
            if greeting_task is not None:
                greeting_task.cancel()
                await asyncio.gather(greeting_task, return_exceptions=True)
            if "session_task" in locals() and not session_task.done():
                session_task.cancel()
                await asyncio.gather(session_task, return_exceptions=True)
            if idle_task is not None:
                idle_task.cancel()
            if assignment_task is not None:
                assignment_task.cancel()
                await asyncio.gather(assignment_task, return_exceptions=True)
            await components.runtime.aclose()
            if transport.connection_state == TransportConnectionState.DISCONNECTED:
                from xymphony_api.telephony.handoff_jobs import acknowledge_yield

                assert worker_id is not None and generation is not None
                with factory.begin() as handoff_sql:
                    acknowledge_yield(handoff_sql, session_id, worker_id, generation)
            sql.rollback()
            if coordinator.owns(worker_id, session_id, generation):
                guard(sql)
            current = sql.get(SessionRow, session_id, populate_existing=True, with_for_update=True)
            if (
                current is not None
                and current.livekit_room == resolved_room
                and worker_id is not None
                and coordinator.owns(worker_id, session_id, generation)
            ):
                guard(sql)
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
        if worker_id is not None and generation is not None:
            coordinator.release(worker_id, session_id, generation)
    logger.info(
        "worker_stopped",
        extra={"session_id": str(session_id)},
    )


def pending_voice_sessions(limit: int = 10) -> list[tuple[UUID, str]]:
    factory = get_session_factory(Settings())
    with factory() as sql:
        rows = sql.execute(
            select(SessionRow.id, SessionRow.livekit_room)
            .where(
                SessionRow.livekit_room.is_not(None),
                SessionRow.status.in_(
                    [SessionStatus.INITIALIZING.value, SessionStatus.ACTIVE.value]
                ),
                ~select(WorkerAssignmentRow.session_id)
                .where(
                    WorkerAssignmentRow.session_id == SessionRow.id,
                    WorkerAssignmentRow.lease_expires_at > func.clock_timestamp(),
                )
                .exists(),
            )
            .order_by(SessionRow.updated_at, SessionRow.id)
            .limit(limit)
        ).all()
    return [(session_id, room) for session_id, room in rows if room]


def mark_worker_failed(session_id: UUID, room: str) -> None:
    factory = get_session_factory(Settings())
    with factory.begin() as sql:
        # Serialize failure reporting with claims, including the absent-row case.
        sql.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": str(session_id)},
        )
        active_owner = sql.scalar(
            select(WorkerAssignmentRow.worker_id).where(
                WorkerAssignmentRow.session_id == session_id,
                WorkerAssignmentRow.lease_expires_at > func.clock_timestamp(),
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
    rooms: dict[UUID, str] = {}
    settings = Settings()
    coordinator = WorkerCoordinator(get_session_factory(settings))
    process_id = await asyncio.to_thread(
        coordinator.register_process,
        identity=f"voice-{uuid4().hex[:12]}",
        capacity=settings.voice_worker_capacity,
    )
    from xymphony_runtime_worker.health import record

    record("voice", process_id)
    draining = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous_signals = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, draining.set)
        except NotImplementedError:
            previous_signals[sig] = signal.getsignal(sig)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(draining.set))

    async def process_heartbeat() -> None:
        while True:
            await asyncio.sleep(5)
            if not await asyncio.to_thread(
                coordinator.heartbeat_process, process_id, draining=draining.is_set()
            ):
                raise RuntimeError("process ownership lost")

    heartbeat_task = asyncio.create_task(process_heartbeat())
    try:
        while not draining.is_set():
            if heartbeat_task.done():
                heartbeat_task.result()
            for session_id, task in list(tasks.items()):
                if not task.done():
                    continue
                del tasks[session_id]
                room = rooms.pop(session_id)
                try:
                    task.result()
                except Exception:
                    logger.exception("voice_worker_failed", extra={"session_id": str(session_id)})
                    await asyncio.to_thread(mark_worker_failed, session_id, room)

            available = settings.voice_worker_capacity - len(tasks)
            if available <= 0:
                await asyncio.sleep(poll_seconds)
                continue
            try:
                pending = await asyncio.to_thread(pending_voice_sessions, available)
            except Exception:
                logger.warning("voice_poll_failed")
                await asyncio.sleep(min(10, poll_seconds * 2))
                continue
            for session_id, room in pending:
                if session_id in tasks:
                    continue
                rooms[session_id] = room
                tasks[session_id] = asyncio.create_task(
                    run_worker(
                        room=room,
                        identity=f"xymphony-worker-{session_id.hex[:12]}",
                        session_id=session_id,
                        idle_seconds=idle_seconds,
                        process_id=process_id,
                    ),
                    name=f"voice-{session_id}",
                )
                logger.info("voice_worker_dispatched", extra={"session_id": str(session_id)})
            await asyncio.sleep(poll_seconds)
    finally:
        draining.set()
        ownership_lost = heartbeat_task.done() and not heartbeat_task.cancelled()
        try:
            if ownership_lost:
                await asyncio.to_thread(coordinator.stop_process, process_id)
            else:
                await asyncio.to_thread(coordinator.heartbeat_process, process_id, draining=True)
        except Exception:
            logger.warning("process_drain_persist_failed")
        if tasks and not ownership_lost:
            await asyncio.wait(tasks.values(), timeout=settings.worker_drain_seconds)
        for task in tasks.values():
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks.values(), return_exceptions=True)
        heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
        if not ownership_lost:
            try:
                await asyncio.to_thread(coordinator.stop_process, process_id)
            except Exception:
                logger.warning("process_stop_persist_failed")
        for sig in (signal.SIGINT, signal.SIGTERM):
            if sig in previous_signals:
                signal.signal(sig, previous_signals[sig])
            else:
                loop.remove_signal_handler(sig)


async def serve_single_session(*, room: str | None, identity: str, session_id: UUID) -> None:
    """The diagnostic single-session entrypoint has the same process fencing."""
    settings = Settings()
    coordinator = WorkerCoordinator(get_session_factory(settings))
    process_id = await asyncio.to_thread(
        coordinator.register_process, identity=identity, capacity=1
    )
    from xymphony_runtime_worker.health import record

    record("voice", process_id)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))

    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(5)
            if not await asyncio.to_thread(
                coordinator.heartbeat_process, process_id, draining=stop.is_set()
            ):
                raise RuntimeError("process ownership lost")

    task = asyncio.create_task(
        run_worker(room=room, identity=identity, session_id=session_id, process_id=process_id)
    )
    watcher = asyncio.create_task(heartbeat())
    stopping = asyncio.create_task(stop.wait())
    try:
        done, _ = await asyncio.wait({task, watcher, stopping}, return_when=asyncio.FIRST_COMPLETED)
        if watcher in done:
            watcher.result()
        if task in done:
            task.result()
    finally:
        stop.set()
        ownership_lost = watcher.done() and not watcher.cancelled()
        try:
            if ownership_lost:
                await asyncio.to_thread(coordinator.stop_process, process_id)
            else:
                await asyncio.to_thread(coordinator.heartbeat_process, process_id, draining=True)
        except Exception:
            logger.warning("process_drain_persist_failed")
        if not task.done() and not ownership_lost:
            await asyncio.wait({task}, timeout=settings.worker_drain_seconds)
        for item in (task, watcher, stopping):
            item.cancel()
        await asyncio.gather(task, watcher, stopping, return_exceptions=True)
        if not ownership_lost:
            try:
                await asyncio.to_thread(coordinator.stop_process, process_id)
            except Exception:
                logger.warning("process_stop_persist_failed")
        for sig in (signal.SIGINT, signal.SIGTERM):
            if sig in previous:
                signal.signal(sig, previous[sig])
            else:
                loop.remove_signal_handler(sig)


def main() -> None:
    from xymphony_api.logging import configure_logging

    configure_logging(Settings().log_level)
    args = build_parser().parse_args()
    try:
        if args.serve:
            asyncio.run(serve_voice_sessions())
        else:
            session_id = parse_session_id(args.session_id)
            asyncio.run(
                serve_single_session(room=args.room, identity=args.identity, session_id=session_id)
            )
    finally:
        from xymphony_api.db import reset_engine
        from xymphony_api.telemetry import shutdown

        shutdown()
        reset_engine()


if __name__ == "__main__":
    main()
