"""Actual worker/bootstrap/SQL pipeline with synthetic providers and media only."""

import asyncio
from importlib import import_module
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from xymphony_api.config import Settings
from xymphony_api.models import ConversationMessageRow, SessionRow, TurnReceiptRow
from xymphony_api.services import SessionService
from xymphony_contracts.enums import EventType, TurnStatus
from xymphony_contracts.media_transport import TransportConnectionState
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import RuntimeInput


@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("shutdown", ["bridge", "customer_pause"])
async def test_real_worker_uses_audio_grant_persists_and_survives_provider_failure(
    factory, seeded, monkeypatch, interrupted, shutdown
):
    main = import_module("xymphony_runtime_worker.main")
    bootstrap = import_module("xymphony_runtime_worker.bootstrap")
    from xymphony_api.telemetry import flush

    raw = factory.kw["bind"].url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", raw)
    for key, value in {
        "LIVEKIT_URL": "wss://synthetic.invalid",
        "LIVEKIT_API_KEY": "synthetic-key",
        "LIVEKIT_API_SECRET": "synthetic-secret-for-local-signing",
    }.items():
        monkeypatch.setenv(key, value)
    settings = Settings(
        _env_file=None,
        database_url=raw,
        voice_enabled=True,
        livekit_url="wss://synthetic.invalid",
        livekit_api_key="synthetic-key",
        livekit_api_secret="synthetic-secret-for-local-signing",
    )
    monkeypatch.setattr(main, "Settings", lambda: settings)
    monkeypatch.setattr(main, "get_session_factory", lambda _: factory)
    monkeypatch.setattr(bootstrap, "get_settings", lambda: settings)
    monkeypatch.setattr(bootstrap, "get_session_factory", lambda _: factory)
    components = []
    llm = FakeLLMProvider(chunks=["Synthetic offline answer."])
    queued, finish = asyncio.Event(), asyncio.Event()

    class Transport(FakeMediaTransport):
        room = SimpleNamespace(remote_participants={})

        def require_browser_participant(self, identity):
            self.owner = identity

        async def wait_for_audio_playout(self):
            queued.set()
            if interrupted:
                await finish.wait()

        def clear_audio_output(self):
            pass

    monkeypatch.setattr(main, "LiveKitMediaTransport", Transport)
    original = bootstrap.build_voice_worker_from_db

    def build(sql, session_id, **kwargs):
        result = original(
            sql,
            session_id,
            llm_provider=llm,
            stt_provider=FakeSTTProvider(),
            tts_provider=FakeTTSProvider(),
            **kwargs,
        )
        components.append(result)
        return result

    monkeypatch.setattr(main, "build_voice_worker_from_db", build)
    with factory.begin() as sql:
        room = SessionService(sql).prepare_voice_session(
            seeded.project_id, seeded.id, connection_id=uuid4()
        )
    task = asyncio.create_task(
        main.run_worker(
            room=room, identity="xymphony-worker-synthetic", session_id=seeded.id, idle_seconds=5
        )
    )
    try:
        async with asyncio.timeout(5):
            while (
                not components
                or components[0].bridge.transport.connection_state
                != TransportConnectionState.CONNECTED
            ):
                if task.done():
                    task.result()
                await asyncio.sleep(0.01)
        runtime = components[0].runtime
        turn_task = asyncio.create_task(
            runtime.handle_input(RuntimeInput.text_input("synthetic local input"))
        )
        if interrupted:
            await asyncio.wait_for(queued.wait(), 5)
            await runtime.handle_input(RuntimeInput.cancel_turn())
        await turn_task
        if runtime._settlement_tasks:
            await asyncio.gather(*tuple(runtime._settlement_tasks))
        assert components[0].bridge.transport.published_output_frames
        with factory() as sql:
            messages = sql.scalars(
                select(ConversationMessageRow).where(ConversationMessageRow.session_id == seeded.id)
            ).all()
            receipts = sql.scalars(
                select(TurnReceiptRow).where(TurnReceiptRow.session_id == seeded.id)
            ).all()
            assert len(messages) == 2 and receipts[0].status == (
                "uncertain" if interrupted else "completed"
            )
            assert all(
                message.status == ("interrupted" if interrupted else "committed")
                for message in messages
            )
            assert receipts[0].request_key.startswith("voice:")
        llm.fail_with = ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            provider_key="fake",
            message="Synthetic capacity rejection",
            retryable=False,
        )
        await runtime.handle_input(RuntimeInput.text_input("synthetic failing input"))
        failed = runtime.turns[-1]
        assert failed.error_code == "llm_rate_limit"
        assert failed.state.to_turn_status() == TurnStatus.FAILED
        errors = [
            event.payload
            for event in runtime.admitted_events
            if event.type == EventType.ERROR and event.turn_id == failed.id
        ]
        assert len(errors) == 1
        assert errors[0].code == "rate_limit"
        assert errors[0].stage == "llm"
        assert errors[0].failure_category == "rate_limit"
        assert errors[0].provider_key == "fake" and errors[0].retryable is False
        with factory() as sql:
            receipt = sql.get(TurnReceiptRow, failed.id)
            assert receipt.status == "uncertain"  # Never automatically replay provider effects.
            assert receipt.error_category == "llm_rate_limit"
            assert not sql.scalar(
                select(ConversationMessageRow.id).where(
                    ConversationMessageRow.turn_id == failed.id,
                    ConversationMessageRow.role == "assistant",
                    ConversationMessageRow.status == "committed",
                )
            )
        assert not task.done(), (
            "Browser provider errors must not trigger telephone fatal-call teardown"
        )
        # A transient rejected turn must not kill the next customer turn or
        # replay the failed request. Prior committed/interrupted rows remain intact.
        llm.fail_with = None
        finish.set()
        await runtime.handle_input(RuntimeInput.text_input("synthetic recovery answer"))
        if runtime._settlement_tasks:
            await asyncio.gather(*tuple(runtime._settlement_tasks))
        assert runtime.running and not task.done()
        with factory() as sql:
            recovered = sql.get(TurnReceiptRow, runtime.turns[-1].id)
            assert recovered.status == "completed" and recovered.error_category is None
            retained = list(sql.scalars(select(ConversationMessageRow).where(
                ConversationMessageRow.session_id == seeded.id
            )))
            assert len(retained) == 4
            assert sum(m.role == "assistant" and m.status == "committed" for m in retained) == (
                1 if interrupted else 2
            )
    finally:
        if components:
            if shutdown == "customer_pause":
                # Browser microphone timeout follows the same voice-stop service path.
                # The assignment watcher must then settle without a fatal worker error.
                with factory.begin() as sql:
                    SessionService(sql).stop_session(
                        seeded.project_id, seeded.id, expected_room=room
                    )
            else:
                await components[0].bridge.shutdown()
        await asyncio.wait_for(task, 8)
        assert await asyncio.to_thread(flush)
    with factory() as sql:
        row = sql.get(SessionRow, seeded.id)
        assert row.status == "paused" and row.livekit_room is None
        assert row.error_code != "voice_worker_failed"
