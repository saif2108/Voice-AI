"""Fault injection only: no SDK socket, microphone, or provider request."""

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from xymphony_contracts.provider import ProviderError
from xymphony_contracts.stt import STTAudioFrame, STTRequest, STTTranscriptChunk
from xymphony_providers import assemblyai_stt as adapter
from xymphony_runtime.cancellation import EventCancellationToken

REQUEST = STTRequest(provider_key="assemblyai", model="universal-streaming")


async def audio():
    yield STTAudioFrame(data=bytes(3200), duration_ms=100)


class Session:
    def __init__(self):
        self.started = asyncio.Event()
        self.closing = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.closed = 0
        self.fail_sender = False
        self.fail_close = False
        self.queue = asyncio.Queue(1)

    async def start(self, **_):
        self.started.set()

    async def send(self, _):
        if self.fail_sender:
            raise OSError("synthetic sender failure")

    async def finish(self):
        await self.queue.put(None)

    async def transcripts(self):
        while True:
            item = await self.queue.get()
            if item is None:
                return
            yield item

    async def close(self):
        self.closing.set()
        await self.release.wait()
        if self.fail_close:
            raise OSError("synthetic close failure")
        self.closed += 1


def provider(session):
    return adapter.AssemblyAISTTProvider(
        api_key="offline-" + uuid4().hex,
        model=REQUEST.model,
        session_factory=lambda _: session,
    )


async def consume(p):
    return [
        chunk async for chunk in p.transcribe(REQUEST, audio(), cancel=EventCancellationToken())
    ]


async def test_sender_exception_cannot_skip_close_or_wait_for_transcript_queue():
    session = Session()
    session.fail_sender = True
    with pytest.raises(ProviderError) as error:
        await asyncio.wait_for(consume(provider(session)), 1)
    assert error.value.category == "network"
    assert session.closed == 1


async def test_sender_token_cancellation_wakes_reader_without_queue_signal():
    session = Session()
    p = provider(session)
    token = EventCancellationToken()

    async def cancelled_audio():
        token.cancel()
        yield STTAudioFrame(data=bytes(3200), duration_ms=100)

    async def run():
        return [chunk async for chunk in p.transcribe(REQUEST, cancelled_audio(), cancel=token)]

    assert await asyncio.wait_for(run(), 1) == []
    assert session.closed == 1


async def test_full_transcript_queue_and_consumer_break_still_close():
    session = Session()
    session.queue.put_nowait(STTTranscriptChunk(text="synthetic", is_final=True))
    p = provider(session)
    stream = p.transcribe(REQUEST, audio(), cancel=EventCancellationToken())
    assert (await anext(stream)).text == "synthetic"
    await asyncio.wait_for(stream.aclose(), 1)
    assert session.closed == 1


async def test_repeated_cancellation_does_not_cancel_or_duplicate_disconnect():
    session = Session()
    session.release.clear()
    p = provider(session)
    task = asyncio.create_task(consume(p))
    await session.closing.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    session.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert session.closed == 1
    await p.aclose()
    assert session.closed == 1


async def test_disconnect_timeout_retains_handle_and_blocks_reconnect(monkeypatch):
    monkeypatch.setattr(adapter, "_CLEANUP_TIMEOUT_SECONDS", 0.01)
    session = Session()
    session.release.clear()
    p = provider(session)
    with pytest.raises(ProviderError, match="unconfirmed"):
        await consume(p)
    assert p._active == {session}
    with pytest.raises(ProviderError, match="unconfirmed"):
        await consume(p)
    assert len(p._cleanups) == 1
    session.release.set()
    await p.aclose()
    assert not p._active
    assert session.closed == 1


async def test_failed_cleanup_is_observed_and_only_teardown_retries():
    session = Session()
    session.fail_close = True
    p = provider(session)
    with pytest.raises(ProviderError, match="cleanup failed"):
        await consume(p)
    assert p._active == {session}
    with pytest.raises(ProviderError, match="unconfirmed"):
        await consume(p)
    session.fail_close = False
    await p.aclose()
    assert not p._active and session.closed == 1


async def test_replacement_provider_cannot_bypass_unknown_close_for_same_account():
    key = uuid4().hex
    old = Session()
    old.fail_close = True
    p = adapter.AssemblyAISTTProvider(
        api_key=key, model=REQUEST.model, session_factory=lambda _: old
    )
    with pytest.raises(ProviderError):
        await consume(p)
    new = Session()
    replacement = adapter.AssemblyAISTTProvider(
        api_key=key + "rotated", model=REQUEST.model, session_factory=lambda _: new
    )
    p.cleanup_scope = replacement.cleanup_scope = "offline-shared-" + key
    with pytest.raises(ProviderError, match="unconfirmed"):
        await consume(replacement)
    assert not new.started.is_set()
    old.fail_close = False
    await consume(replacement)
    assert old.closed == 1 and new.closed == 1


async def test_duplicate_shutdown_joins_same_teardown():
    session = Session()
    session.release.clear()
    p = provider(session)
    turn = asyncio.create_task(consume(p))
    await session.closing.wait()
    a, b = asyncio.create_task(p.aclose()), asyncio.create_task(p.aclose())
    await asyncio.sleep(0)
    session.release.set()
    results = await asyncio.gather(turn, a, b, return_exceptions=True)
    assert isinstance(results[0], asyncio.CancelledError)
    assert results[1:] == [None, None]
    assert session.closed == 1


@pytest.mark.parametrize(
    "message,category",
    [
        ("429 rate limit", "rate_limit"),
        ("Too many concurrent sessions code=1008", "concurrent_capacity"),
        ("five sessions per minute", "session_start_rate"),
        ("Unauthorized Connection code=1008", "unknown"),
        ("401 authentication failed", "auth"),
        ("invalid model", "invalid_configuration"),
        ("provider overloaded", "overload"),
        ("arbitrary error", "unknown"),
    ],
)
def test_classification_requires_specific_evidence(message, category):
    assert adapter._normalize_assemblyai_error(Exception(message)).category == category


async def test_local_rolling_limit_is_atomic_and_close_never_refunds(monkeypatch):
    # The default SDK boundary limiter is shared by credential, not provider instance.
    clock = [100.0]
    monkeypatch.setattr(adapter.time, "monotonic", lambda: clock[0])
    key = uuid4().hex
    providers = [adapter.AssemblyAISTTProvider(api_key=key, model=REQUEST.model) for _ in range(6)]
    results = await asyncio.gather(*(p._admit_start() for p in providers), return_exceptions=True)
    assert sum(result is None for result in results) == 5
    error = next(result for result in results if isinstance(result, ProviderError))
    assert error.category == "session_start_rate" and error.retry_after_seconds == 60
    await providers[0].aclose()
    with pytest.raises(ProviderError):
        await providers[-1]._admit_start()
    clock[0] += 60
    await providers[-1]._admit_start()


async def test_sdk_swallowed_socket_close_error_retains_handle_until_confirmed():
    socket = SimpleNamespace(close_code=None)
    calls = []

    async def disconnect(**kwargs):
        calls.append(kwargs)

    client = SimpleNamespace(_websocket=socket, disconnect=disconnect)
    session = adapter._AssemblyAISession("offline")
    session._client = client
    with pytest.raises(RuntimeError, match="not confirmed"):
        await session.close()
    assert session._client is client and not session._closed
    socket.close_code = 1000
    await session.close()
    await session.close()
    assert session._client is None and len(calls) == 2


async def test_runtime_shutdown_waits_for_adapter_close_and_releases_it():
    from tests.unit.runtime.voice_helpers import make_voice_runtime
    from xymphony_runtime import RuntimeInput

    session = Session()
    session.release.clear()
    p = provider(session)
    runtime = make_voice_runtime(stt_provider=p)
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await session.started.wait()
    stop = asyncio.create_task(runtime.stop())
    await session.closing.wait()
    assert not stop.done()
    session.release.set()
    await stop
    await runtime.aclose()
    assert session.closed == 1 and not p._active


async def test_begin_and_local_close_are_separate_from_connection_attempt(monkeypatch, caplog):
    import logging

    from assemblyai.streaming.v3 import RealTimeEvents

    class Client:
        def __init__(self, *args, **kwargs):
            self.handlers = {}
            self._websocket = SimpleNamespace(close_code=None)

        def on(self, event, callback):
            self.handlers[event] = callback

        async def connect(self, params):
            await self.handlers[RealTimeEvents.Begin](self, SimpleNamespace(id="opaque-vendor-id"))

        async def stream(self, data):
            await self.handlers[RealTimeEvents.Turn](
                self, SimpleNamespace(transcript="private synthetic transcript", end_of_turn=True)
            )

        async def disconnect(self, *, terminate):
            if terminate:
                await self.handlers[RealTimeEvents.Termination](self, SimpleNamespace())
            self._websocket.close_code = 1000

    monkeypatch.setattr("assemblyai.streaming.v3.AsyncRealTimeTranscriber", Client)
    p = adapter.AssemblyAISTTProvider(api_key=uuid4().hex, model=REQUEST.model)
    caplog.set_level(logging.INFO, logger=adapter.__name__)
    await consume(p)
    names = [record.event_type for record in caplog.records if hasattr(record, "event_type")]
    for name in [
        "connection_attempt",
        "session_established",
        "termination_requested",
        "termination_acknowledged",
        "local_closure_confirmed",
    ]:
        assert names.count(name) == 1
    records = str([record.__dict__ for record in caplog.records])
    assert p._api_key not in records and "private synthetic transcript" not in records
    assert "opaque-vendor-id" not in records
