"""Conversation leases against a fake SDK: no sockets, credentials, or devices."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from assemblyai.streaming.v3 import RealTimeEvents

from xymphony_contracts.provider import ProviderError
from xymphony_contracts.stt import STTAudioFrame, STTRequest
from xymphony_providers import assemblyai_stt as adapter
from xymphony_runtime.cancellation import EventCancellationToken


@pytest.fixture
def sdk(monkeypatch):
    clients = []

    class Client:
        def __init__(self, *args, **kwargs):
            self.handlers = {}
            self._websocket = SimpleNamespace(close_code=None)
            self._stop_event = asyncio.Event()
            self.order = 0
            self.sent = asyncio.Event()
            self.auto_final = True
            self.endpoints = 0
            self.disconnects = []
            self.fail_close = False
            clients.append(self)

        def on(self, event, callback):
            self.handlers[event] = callback

        async def connect(self, params):
            self.params = params
            await self.handlers[RealTimeEvents.Begin](self, SimpleNamespace(id="offline"))

        async def final(self, *, order=None, text=None):
            await self.handlers[RealTimeEvents.Turn](
                self,
                SimpleNamespace(
                    transcript=text or f"utterance {self.order}",
                    end_of_turn=True,
                    turn_order=self.order if order is None else order,
                ),
            )
            if order is None:
                self.order += 1

        async def stream(self, data):
            self.sent.set()
            if self.auto_final:
                await self.final()

        async def force_endpoint(self):
            self.endpoints += 1
            await self.final()

        async def disconnect(self, *, terminate):
            self.disconnects.append(terminate)
            if self.fail_close:
                raise OSError("offline close failed")
            self._websocket.close_code = 1000
            self._stop_event.set()

    monkeypatch.setattr("assemblyai.streaming.v3.AsyncRealTimeTranscriber", Client)
    return clients


def request(**changes):
    return STTRequest(
        **dict(
            provider_key="assemblyai",
            model="universal-streaming",
            session_id=uuid4(),
            turn_id=uuid4(),
            **changes,
        )
    )


async def audio(*, open_input=False):
    yield STTAudioFrame(data=bytes(3200), duration_ms=100)
    if open_input:
        await asyncio.Event().wait()


async def consume(provider, req, *, token=None, open_input=False):
    return [
        chunk
        async for chunk in provider.transcribe(
            req, audio(open_input=open_input), cancel=token or EventCancellationToken()
        )
    ]


def provider():
    return adapter.AssemblyAISTTProvider(
        api_key="offline-" + uuid4().hex, model="universal-streaming"
    )


async def test_eight_turns_one_connection_and_one_account_admission(sdk):
    p, req = provider(), request()
    admission = p.start_admission = AsyncMock()
    try:
        for index in range(8):
            chunks = await consume(p, req.model_copy(update={"turn_id": uuid4()}), open_input=True)
            assert [c.text for c in chunks] == [f"utterance {index}"]
            assert not p._io_tasks and not p._owners and not p.has_pending_cleanup
        assert len(sdk) == 1
        assert admission.await_count == 1
        assert not sdk[0].disconnects
        assert sdk[0].endpoints == 0
    finally:
        await p.aclose()
    assert sdk[0].disconnects == [False]
    assert not p._active


async def test_local_audio_end_forces_endpoint_without_disconnect(sdk):
    p, req = provider(), request()
    # First turn opens the socket; second exercises local rather than vendor VAD.
    try:
        await consume(p, req)
        sdk[0].auto_final = False
        assert (await consume(p, req))[0].text == "utterance 1"
        assert sdk[0].endpoints == 1 and not sdk[0].disconnects
        assert len(sdk) == 1
    finally:
        await p.aclose()


async def test_cancel_active_reused_connection_then_reconnect_and_fence_callbacks(sdk):
    p, req = provider(), request()
    admission = p.start_admission = AsyncMock()
    try:
        await consume(p, req)
        old = sdk[0]
        old.auto_final = False
        old.sent.clear()
        task = asyncio.create_task(consume(p, req, open_input=True))
        await asyncio.wait_for(old.sent.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await old.final(text="late cancelled transcript")
        assert old.disconnects == [False]
        assert (await consume(p, req))[0].text == "utterance 0"
        assert len(sdk) == 2 and admission.await_count == 2
    finally:
        await p.aclose()


async def test_idle_callbacks_and_duplicate_vendor_finals_do_not_cross_turns(sdk):
    p, req = provider(), request()
    try:
        await consume(p, req)
        await sdk[0].final(text="idle callback")
        # Simulate a formatted replay arriving only after the next lease starts.
        original = sdk[0].stream

        async def replay_then_send(data):
            await sdk[0].final(order=1, text="formatted stale final")
            await original(data)

        sdk[0].stream = replay_then_send
        assert [c.text for c in await consume(p, req)] == ["utterance 2"]
        assert len(sdk) == 1
    finally:
        await p.aclose()


@pytest.mark.parametrize("change", ["conversation", "model", "language", "no_session"])
async def test_reuse_is_scoped_to_conversation_and_wire_configuration(sdk, change):
    p, req = provider(), request()
    updates = {
        "conversation": {"session_id": uuid4()},
        "model": {"model": "universal-streaming-english"},
        "language": {"language": "hi-IN"},
        "no_session": {"session_id": None},
    }
    try:
        await consume(p, req)
        await consume(p, req.model_copy(update=updates[change]))
        assert len(sdk) == 2 and sdk[0].disconnects == [False]
    finally:
        await p.aclose()


@pytest.mark.parametrize("failure", ["error", "termination", "socket", "stopped"])
async def test_idle_dead_connection_is_closed_before_admitted_reconnect(sdk, failure):
    p, req = provider(), request()
    admission = p.start_admission = AsyncMock()
    try:
        await consume(p, req)
        old = sdk[0]
        if failure == "error":
            await old.handlers[RealTimeEvents.Error](old, OSError("offline failure"))
        elif failure == "termination":
            await old.handlers[RealTimeEvents.Termination](old, SimpleNamespace())
        elif failure == "socket":
            old._websocket.close_code = 1000
        else:
            old._stop_event.set()
        await consume(p, req)
        assert len(sdk) == 2 and admission.await_count == 2
        assert old.disconnects == [False]
    finally:
        await p.aclose()


async def test_uncertain_idle_cleanup_blocks_reconnect_and_admission(sdk):
    p, req = provider(), request()
    admission = p.start_admission = AsyncMock()
    try:
        await consume(p, req)
        sdk[0].fail_close = True
        sdk[0]._stop_event.set()
        with pytest.raises(ProviderError) as rejected:
            await consume(p, req)
        assert rejected.value.category == "cleanup_unknown"
        assert len(sdk) == 1 and admission.await_count == 1
        sdk[0].fail_close = False
        await consume(p, req)
        assert len(sdk) == 2 and admission.await_count == 2
    finally:
        sdk[0].fail_close = False
        await p.aclose()


async def test_actual_connections_still_hit_five_start_account_guard(sdk):
    p, req = provider(), request()
    try:
        for _ in range(5):
            await consume(p, req)
            sdk[-1]._stop_event.set()
        with pytest.raises(ProviderError) as rejected:
            await consume(p, req)
        assert rejected.value.category == "session_start_rate"
        assert rejected.value.retry_after_seconds > 0
        assert len(sdk) == 5
    finally:
        await p.aclose()


async def test_overlapping_consumers_are_rejected_without_second_admission(sdk):
    p, req = provider(), request()
    try:
        await consume(p, req)
        sdk[0].auto_final = False
        sdk[0].sent.clear()
        task = asyncio.create_task(consume(p, req, open_input=True))
        await asyncio.wait_for(sdk[0].sent.wait(), 1)
        with pytest.raises(ProviderError) as rejected:
            await consume(p, req)
        assert rejected.value.category == "stream_busy" and len(sdk) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        await p.aclose()


async def test_consumer_closing_at_final_does_not_retain_unsettled_lease(sdk):
    p, req = provider(), request()
    try:
        stream = p.transcribe(req, audio(open_input=True), cancel=EventCancellationToken())
        assert (await anext(stream)).is_final
        await stream.aclose()
        assert sdk[0].disconnects == [False] and p._idle is None
        await consume(p, req)
        assert len(sdk) == 2
    finally:
        await p.aclose()


async def test_token_cancelled_at_final_closes_connection_instead_of_reusing(sdk):
    p, req, token = provider(), request(), EventCancellationToken()
    try:
        stream = p.transcribe(req, audio(open_input=True), cancel=token)
        assert (await anext(stream)).is_final
        token.cancel()
        assert [chunk async for chunk in stream] == []
        assert sdk[0].disconnects == [False] and p._idle is None
        await consume(p, req)
        assert len(sdk) == 2
    finally:
        await p.aclose()


async def test_shutdown_cancels_active_reused_lease_and_closes_once(sdk):
    p, req = provider(), request()
    await consume(p, req)
    sdk[0].auto_final = False
    sdk[0].sent.clear()
    task = asyncio.create_task(consume(p, req, open_input=True))
    await asyncio.wait_for(sdk[0].sent.wait(), 1)
    await p.aclose()
    with pytest.raises(asyncio.CancelledError):
        await task
    await p.aclose()
    assert sdk[0].disconnects == [False] and not p._active
    with pytest.raises(RuntimeError, match="closed"):
        await consume(p, req)


async def test_unexpected_termination_does_not_complete_an_active_utterance(sdk):
    p, req = provider(), request()
    try:
        await consume(p, req)
        sdk[0].auto_final = False
        sdk[0].sent.clear()
        task = asyncio.create_task(consume(p, req, open_input=True))
        await asyncio.wait_for(sdk[0].sent.wait(), 1)
        await sdk[0].handlers[RealTimeEvents.Termination](sdk[0], SimpleNamespace())
        with pytest.raises(ProviderError) as rejected:
            await asyncio.wait_for(task, 1)
        assert rejected.value.category == "network"
        assert sdk[0].disconnects == [False] and p._idle is None
    finally:
        await p.aclose()


@pytest.mark.parametrize("local_endpoint", [False, True])
async def test_offline_browser_double_eight_bursts_reuse_one_connection(
    monkeypatch, local_endpoint
):
    from tests.manual.offline_voice_browser import (
        BURST_DURATION_SECONDS,
        BURST_START_SECONDS,
        SCRIPTS,
        VERSION,
        WAV_DURATION_SECONDS,
        speech_double,
    )

    state = {"index": 0}
    clients = []
    double = speech_double(state)

    def create(*args, **kwargs):
        client = double(*args, **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr("assemblyai.streaming.v3.AsyncRealTimeTranscriber", create)
    p, req = provider(), request()
    admission = p.start_admission = AsyncMock()

    async def burst():
        # A single burst has many stream() calls, just as a WAV microphone does.
        for _ in range(BURST_DURATION_SECONDS * 10):
            yield STTAudioFrame(data=b"\x00\x20" * 1600, duration_ms=100)
        if not local_endpoint:
            for _ in range(7):
                yield STTAudioFrame(data=bytes(3200), duration_ms=100)
            await asyncio.Event().wait()

    try:
        assert VERSION == "d8fb1e2b-8610-4970-93d3-4bc38d81cb93"
        assert BURST_START_SECONDS == (3, 25, 48, 71, 94, 117, 140, 163)
        assert WAV_DURATION_SECONDS == 190
        for index, expected in enumerate(SCRIPTS):
            async with asyncio.timeout(1):
                chunks = [
                    chunk
                    async for chunk in p.transcribe(
                        req.model_copy(update={"turn_id": uuid4()}),
                        burst(),
                        cancel=EventCancellationToken(),
                    )
                ]
            assert [chunk.text for chunk in chunks] == [expected]
            assert state["index"] == index + 1
            # Repeated local endpoints/silence cannot consume another script.
            await clients[0].force_endpoint()
            await clients[0].stream(bytes(3200))
            assert state["index"] == index + 1
        assert len(SCRIPTS) == len(BURST_START_SECONDS) == 8
        assert len(clients) == admission.await_count == 1
        assert clients[0]._turn_order == 8
        assert clients[0]._websocket.close_code is None
    finally:
        await p.aclose()
    assert clients[0]._stop_event.is_set() and clients[0]._websocket.close_code == 1000
