from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from importlib import import_module
from threading import Barrier
from uuid import uuid4

import pytest

from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.models import SessionRow, WorkerAssignmentRow
from xymphony_api.persistence.scoped import ScopedSessionRepository
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService
from xymphony_api.voice_policy import browser_identity
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_contracts.enums import SessionStatus


def acquire(factory, session, attempt):
    with factory.begin() as sql:
        return SessionService(sql).prepare_voice_session(
            session.project_id, session.id, connection_id=attempt
        )


def test_two_browser_transactions_have_only_one_owner(factory, seeded):
    barrier = Barrier(2)

    def start(attempt):
        barrier.wait(timeout=5)
        try:
            return acquire(factory, seeded, attempt)
        except ConflictError as exc:
            assert exc.code == "voice_connection_owned"
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(start, [uuid4(), uuid4()]))
    rooms = [room for room in results if room is not None]
    assert len(rooms) == 1
    with factory() as sql:
        assert sql.get(SessionRow, seeded.id).livekit_room == rooms[0]


def test_token_retry_reuses_identity_and_room(factory, seeded):
    attempt = uuid4()
    room = acquire(factory, seeded, attempt)
    assert acquire(factory, seeded, attempt) == room
    assert browser_identity(room) == "browser-" + attempt.hex


def test_old_stop_cannot_pause_new_connection(factory, seeded):
    old = acquire(factory, seeded, uuid4())
    with factory.begin() as sql:
        SessionService(sql).stop_session(seeded.project_id, seeded.id, expected_room=old)
    new = acquire(factory, seeded, uuid4())
    with factory.begin() as sql:
        result = SessionService(sql).stop_session(seeded.project_id, seeded.id, expected_room=old)
        assert result.livekit_room == new and result.status == SessionStatus.INITIALIZING


def test_old_worker_repository_cannot_pause_new_room(factory, seeded):
    old = acquire(factory, seeded, uuid4())
    repository = ScopedSessionRepository(factory, expected_room=old)
    old_snapshot = repository.get_session(seeded.id)
    with factory.begin() as sql:
        SessionService(sql).stop_session(seeded.project_id, seeded.id, expected_room=old)
    new = acquire(factory, seeded, uuid4())
    with pytest.raises(PermissionError, match="stale_voice_connection"):
        repository.update_session(old_snapshot.model_copy(update={"status": SessionStatus.PAUSED}))
    with factory() as sql:
        assert sql.get(SessionRow, seeded.id).livekit_room == new
        assert sql.get(SessionRow, seeded.id).status == "initializing"


def test_stale_heartbeat_and_release_cannot_change_new_generation(factory, seeded):
    coordinator = WorkerCoordinator(factory)
    first, second = [
        coordinator.register(
            organization_id=seeded.organization_id,
            project_id=seeded.project_id,
            identity=uuid4().hex,
        )
        for _ in range(2)
    ]
    assert coordinator.claim(first, seeded.id)
    generation = coordinator.generation(first, seeded.id)
    with factory.begin() as sql:
        sql.get(WorkerAssignmentRow, seeded.id).lease_expires_at = datetime.now(UTC) - timedelta(
            seconds=1
        )
    assert coordinator.claim(second, seeded.id)
    assert not coordinator.heartbeat(first, seeded.id, generation)
    coordinator.release(first, seeded.id, generation)
    assert coordinator.owns(second, seeded.id, generation + 1)


def test_expired_pending_attempt_can_be_replaced_without_dispatcher(factory, seeded):
    old = acquire(factory, seeded, uuid4())
    with factory.begin() as sql:
        sql.get(SessionRow, seeded.id).livekit_room = old.rsplit("-", 1)[0] + "-1"
    new = acquire(factory, seeded, uuid4())
    assert new != old


def test_cross_project_attempt_does_not_acquire_or_release(factory, seeded):
    room = acquire(factory, seeded, uuid4())
    with factory.begin() as sql:
        with pytest.raises(NotFoundError):
            SessionService(sql).prepare_voice_session(uuid4(), seeded.id, connection_id=uuid4())
    with factory() as sql:
        assert sql.get(SessionRow, seeded.id).livekit_room == room


def test_concurrent_session_creation_retries_create_one_record(factory, seeded):
    barrier = Barrier(2)
    key = uuid4()

    def create(_):
        barrier.wait(timeout=5)
        with factory.begin() as sql:
            return (
                SessionService(sql)
                .create_session(
                    seeded.project_id,
                    SessionCreateRequest(
                        agent_id=seeded.agent_id,
                        agent_version_id=seeded.agent_version_id,
                        client_request_id=key,
                    ),
                )
                .id
            )

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(create, range(2)))
    assert ids[0] == ids[1] and ids[0] != seeded.id


def test_dispatcher_expires_pending_attempt_with_persisted_reason(factory, seeded, monkeypatch):
    from xymphony_api.config import Settings

    main = import_module("xymphony_runtime_worker.main")
    room = acquire(factory, seeded, uuid4())
    with factory.begin() as sql:
        sql.get(SessionRow, seeded.id).livekit_room = room.rsplit("-", 1)[0] + "-1"
    monkeypatch.setattr(
        main,
        "Settings",
        lambda: Settings(
            _env_file=None,
            voice_enabled=True,
            livekit_url="wss://synthetic.invalid",
            livekit_api_key="synthetic",
            livekit_api_secret="synthetic",
        ),
    )
    monkeypatch.setattr(main, "get_session_factory", lambda _: factory)
    assert seeded.id not in dict(main.pending_voice_sessions(limit=100))
    with factory() as sql:
        row = sql.get(SessionRow, seeded.id)
        assert row.status == "paused" and row.livekit_room is None
        assert row.error_code == "voice_assignment_timeout"


def test_failure_report_cannot_damage_replacement_room(factory, seeded, monkeypatch):
    main = import_module("xymphony_runtime_worker.main")
    monkeypatch.setattr(main, "get_session_factory", lambda _: factory)
    old = acquire(factory, seeded, uuid4())
    main.mark_worker_failed(seeded.id, old)
    with factory() as sql:
        row = sql.get(SessionRow, seeded.id)
        assert row.status == "paused" and row.error_code == "voice_worker_failed"
        assert row.livekit_room is None
    new = acquire(factory, seeded, uuid4())
    main.mark_worker_failed(seeded.id, old)
    with factory() as sql:
        row = sql.get(SessionRow, seeded.id)
        assert row.livekit_room == new and row.status == "initializing"


def test_interrupted_generated_text_does_not_complete_business_receipt(factory, seeded):
    from xymphony_api.models import TurnReceiptRow
    from xymphony_api.persistence.scoped import ScopedConversationRepository
    from xymphony_api.turn_receipts import PostgresTurnBoundary
    from xymphony_contracts.enums import MessageRole, MessageStatus
    from xymphony_runtime.conversation import build_text_message, committed_messages_to_llm

    boundary = PostgresTurnBoundary(factory, session_id=seeded.id, project_id=seeded.project_id)
    turn = uuid4()
    boundary.begin(turn)
    boundary.running(turn, "synthetic")
    repository = ScopedConversationRepository(
        factory, complete=lambda *_: pytest.fail("Interrupted output cannot complete a receipt")
    )
    messages = tuple(
        build_text_message(
            session_id=seeded.id,
            turn_id=turn,
            organization_id=seeded.organization_id,
            role=role,
            text="synthetic generated text",
            part_metadata={"delivery_status": "interrupted_delivery_uncertain"},
        ).model_copy(update={"status": MessageStatus.INTERRUPTED})
        for role in (MessageRole.USER, MessageRole.ASSISTANT)
    )
    repository.append_interrupted_exchange(messages)
    persisted = repository.list_messages(seeded.id)
    assert len(persisted) == 2 and all(m.status == MessageStatus.INTERRUPTED for m in persisted)
    assert not committed_messages_to_llm(persisted)
    with factory() as sql:
        assert sql.get(TurnReceiptRow, turn).status == "running"


@pytest.mark.parametrize("voice", [True, False])
def test_replacement_reconciles_only_voice_receipts_without_replaying(factory, seeded, voice):
    from xymphony_api.models import TurnReceiptRow
    from xymphony_api.turn_receipts import PostgresTurnBoundary

    coordinator = WorkerCoordinator(factory)
    first, second = [
        coordinator.register(
            organization_id=seeded.organization_id,
            project_id=seeded.project_id,
            identity=uuid4().hex,
        )
        for _ in range(2)
    ]
    assert coordinator.claim(first, seeded.id)
    generation = coordinator.generation(first, seeded.id)
    boundary = PostgresTurnBoundary(
        factory, session_id=seeded.id, project_id=seeded.project_id, voice=voice
    )
    turn = uuid4()
    boundary.begin(turn)
    boundary.running(turn, "synthetic input")
    coordinator.release(first, seeded.id, generation)
    assert coordinator.claim(second, seeded.id)
    with factory() as sql:
        receipt = sql.get(TurnReceiptRow, turn)
        assert receipt.status == ("uncertain" if voice else "running")
        assert receipt.error_category == ("voice_owner_replaced" if voice else None)
    assert not coordinator.heartbeat(first, seeded.id, generation)
