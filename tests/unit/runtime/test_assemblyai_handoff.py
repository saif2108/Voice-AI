"""Real adapters/orchestrator, mocked SDK boundaries. No sockets or devices."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from assemblyai.streaming.v3 import RealTimeEvents, TurnEvent
from openai import APIError
from tests.unit.runtime.bridge_helpers import bridge_transport_config
from tests.unit.runtime.pipeline_helpers import pipeline_context, pipeline_tts_config

from xymphony_contracts.enums import EventType
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_providers.assemblyai_stt import AssemblyAISTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_providers.groq_llm import GroqLLMProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import (
    AgentRuntime,
    LLMRuntimeConfig,
    RuntimeInput,
    RuntimeMediaBridge,
    STTRuntimeConfig,
)
from xymphony_runtime.persistence.memory import InMemoryConversationRepository

USER_TEXT = "A fictional collision at Synthetic Cedar Road."
ANSWER = "Please tell me the incident date."


class ClientEvents(FakeMediaTransport):
    def __init__(self):
        super().__init__()
        self.events = []

    def publish_runtime_event(self, payload):
        self.events.append(payload)


@pytest.fixture
def handoff(monkeypatch):
    clients = []
    speech = SimpleNamespace(partial=False, error=False, termination_error=False)

    class SpeechClient:
        def __init__(self, *args, **kwargs):
            self.handlers = {}
            self._websocket = None
            self.transcribed = asyncio.Event()
            self.repeat = False
            self.closed = False
            self.turn_order = 0
            clients.append(self)

        def on(self, event, callback):
            self.handlers[event] = callback

        async def connect(self, params):
            pass

        async def stream(self, data):
            event = TurnEvent(
                type="Turn",
                turn_order=self.turn_order,
                turn_is_formatted=False,
                end_of_turn=not speech.partial,
                transcript=USER_TEXT,
                end_of_turn_confidence=1,
                words=[],
            )
            await self.handlers[RealTimeEvents.Turn](self, event)
            if speech.error:
                await self.handlers[RealTimeEvents.Error](
                    self, SimpleNamespace(error="synthetic provider failure")
                )
            if self.repeat:
                await self.handlers[RealTimeEvents.Turn](self, event)
            if not speech.partial:
                self.turn_order += 1
            self.transcribed.set()

        async def force_endpoint(self):
            if speech.termination_error:
                await self.handlers[RealTimeEvents.Error](
                    self, SimpleNamespace(error="synthetic endpoint failure")
                )

        async def disconnect(self, *, terminate):
            self.closed = True
            if terminate:
                if speech.termination_error:
                    await self.handlers[RealTimeEvents.Error](
                        self, SimpleNamespace(error="synthetic termination failure")
                    )
                await self.handlers[RealTimeEvents.Termination](self, SimpleNamespace())

    monkeypatch.setattr("assemblyai.streaming.v3.AsyncRealTimeTranscriber", SpeechClient)
    called = asyncio.Event()
    release = asyncio.Event()
    release.set()

    async def create(**kwargs):
        called.set()
        await release.wait()

        async def response():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content=ANSWER, tool_calls=None),
                        finish_reason="stop",
                    )
                ],
                usage=None,
            )

        return response()

    completion = AsyncMock(side_effect=create)
    llm = GroqLLMProvider(
        model="openai/gpt-oss-20b",
        api_key="offline-synthetic-only",
        client=SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=completion))
        ),
    )
    # Admission is account-scoped; isolate synthetic accounts across tests.
    stt = AssemblyAISTTProvider(api_key="offline-" + uuid4().hex, model="universal-streaming")
    tts = FakeTTSProvider(chunks=["offline-pcm"], chunk_audio={"offline-pcm": bytes(640)})
    repository = InMemoryConversationRepository()
    runtime = AgentRuntime(
        pipeline_context(),
        llm_provider=llm,
        llm_config=LLMRuntimeConfig(provider_key="groq", model="openai/gpt-oss-20b"),
        stt_provider=stt,
        stt_config=STTRuntimeConfig(
            provider_key="assemblyai",
            model="universal-streaming",
        ),
        tts_provider=tts,
        tts_config=pipeline_tts_config(),
        conversation_repository=repository,
    )
    transport = ClientEvents()
    bridge = RuntimeMediaBridge(runtime=runtime, transport=transport, tts_output_resolver=tts)
    return SimpleNamespace(
        bridge=bridge,
        runtime=runtime,
        clients=clients,
        completion=completion,
        called=called,
        release=release,
        repository=repository,
        tts=tts,
        transport=transport,
        speech=speech,
    )


async def start_speech(h, *, repeat=False):
    await h.runtime.handle_input(RuntimeInput.user_speech_started())
    # A subsequent turn leases the existing connection rather than creating one.
    async with asyncio.timeout(2):
        while not h.runtime._stt_provider._io_tasks:
            await asyncio.sleep(0)
    h.clients[-1].transcribed.clear()
    h.clients[-1].repeat = repeat
    await h.runtime.handle_input(RuntimeInput.audio_frame(bytes(3200), duration_ms=100))
    await asyncio.wait_for(h.clients[-1].transcribed.wait(), 2)


async def wait_complete(h):
    async with asyncio.timeout(2):
        while not h.runtime.turns[-1].state.is_terminal:
            await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("repeat", [False, True])
async def test_final_sdk_turn_drives_llm_persistence_and_audio_without_local_vad_end(
    handoff, repeat
):
    h = handoff
    running = asyncio.create_task(h.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        await start_speech(h, repeat=repeat)
        # Deliberately never inject local user_speech_ended: the vendor has
        # already supplied a final Turn, just as the real UI displayed it.
        await asyncio.wait_for(h.called.wait(), 1)
        await wait_complete(h)
        assert h.completion.await_count == 1
        request = h.completion.call_args.kwargs
        assert request["model"] == "openai/gpt-oss-20b"
        assert request["messages"][-1] == {"role": "user", "content": USER_TEXT}
        messages = h.repository.list_messages(h.runtime.context.session_id)
        assert [message.role.value for message in messages] == ["user", "assistant"]
        assert messages[0].parts[0].payload["text"] == USER_TEXT
        assert messages[1].parts[0].payload["text"] == ANSWER
        assert h.tts.requests[0].text == ANSWER
        assert h.transport.published_output_frames
        types = [event["type"] for event in h.transport.events]
        assert types.index("TranscriptFrame") < types.index("UserSpeechEnded")
        assert types.index("UserSpeechEnded") < types.index("TTSChunk")
        # A delayed local VAD end must not run the same utterance a second time.
        await h.runtime.handle_input(RuntimeInput.user_speech_ended())
        assert h.completion.await_count == 1
        assert len(h.repository.list_messages(h.runtime.context.session_id)) == 2
    finally:
        await h.bridge.shutdown()
        await running


@pytest.mark.asyncio
async def test_next_speech_turn_uses_the_committed_conversation_context(handoff):
    h = handoff
    await h.runtime.start()
    try:
        await start_speech(h)
        await asyncio.wait_for(h.called.wait(), 1)
        await wait_complete(h)
        h.called.clear()
        await start_speech(h)
        await asyncio.wait_for(h.called.wait(), 1)
        await wait_complete(h)
        assert h.completion.await_count == 2
        assert h.completion.call_args.kwargs["messages"] == [
            {"role": "user", "content": USER_TEXT},
            {"role": "assistant", "content": ANSWER},
            {"role": "user", "content": USER_TEXT},
        ]
        assert len(h.repository.list_messages(h.runtime.context.session_id)) == 4
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()


@pytest.mark.asyncio
async def test_partial_transcript_and_late_final_after_cancellation_never_invoke_llm(handoff):
    h = handoff
    h.speech.partial = True
    await h.runtime.start()
    try:
        await start_speech(h)
        await h.runtime.handle_input(RuntimeInput.cancel_turn())
        # Delayed SDK callbacks must not resurrect the cancelled turn.
        await h.clients[0].handlers[RealTimeEvents.Turn](
            h.clients[0],
            TurnEvent(
                type="Turn",
                turn_order=0,
                turn_is_formatted=True,
                end_of_turn=True,
                transcript=USER_TEXT,
                end_of_turn_confidence=1,
                words=[],
            ),
        )
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()
    assert h.completion.await_count == 0
    assert not h.tts.requests
    assert not h.repository.list_messages(h.runtime.context.session_id)


@pytest.mark.asyncio
async def test_cancellation_during_llm_prevents_stale_persistence_and_speech(handoff):
    h = handoff
    h.release.clear()
    await h.runtime.start()
    try:
        await start_speech(h)
        await asyncio.wait_for(h.called.wait(), 1)
        await h.runtime.handle_input(RuntimeInput.cancel_turn())
        h.release.set()
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()
    assert h.completion.await_count == 1
    assert not h.tts.requests
    assert not h.repository.list_messages(h.runtime.context.session_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["stt", "stt_finish", "llm", "llm_tool", "tts"])
async def test_provider_failures_reach_the_client_without_false_assistant_messages(handoff, stage):
    h = handoff
    if stage == "stt":
        h.speech.partial = True
        h.speech.error = True
    elif stage == "stt_finish":
        h.speech.partial = True
        h.speech.termination_error = True
    elif stage == "llm":
        h.completion.side_effect = RuntimeError("synthetic-private-vendor-diagnostic")
    elif stage == "llm_tool":

        async def create(**kwargs):
            async def response():
                raise APIError(
                    "synthetic-private-vendor-diagnostic",
                    request=httpx.Request("POST", "https://synthetic.invalid"),
                    body={"code": "tool_use_failed"},
                )
                yield

            return response()

        h.completion.side_effect = create
    else:
        h.tts.fail_with = ProviderError(
            code=ProviderErrorCode.AUTH, provider_key="fake", message="Synthetic TTS rejected"
        )
    running = asyncio.create_task(h.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        await start_speech(h)
        if stage == "stt_finish":
            await h.runtime.handle_input(RuntimeInput.user_speech_ended())
        await wait_complete(h)
        errors = [event for event in h.transport.events if event["type"] == "Error"]
        assert errors and errors[-1]["stage"] == stage.split("_")[0]
        if stage == "llm_tool":
            assert errors[-1]["failure_category"] == "tool_use_failed"
            assert errors[-1]["retryable"] is False
        assert "synthetic-private-vendor-diagnostic" not in str(errors)
        assert len(h.tts.requests) == (1 if stage == "tts" else 0)
        assert not h.transport.published_output_frames
        assert not h.repository.list_messages(h.runtime.context.session_id)
        assert h.completion.await_count == (1 if stage in {"llm", "llm_tool", "tts"} else 0)
    finally:
        await h.bridge.shutdown()
        await running


@pytest.mark.asyncio
async def test_handoff_admission_error_is_surfaced_instead_of_only_background_logging(handoff):
    h = handoff

    def rejected(*_):
        raise PermissionError("synthetic-private-ownership-detail")

    h.runtime._turn_boundary = SimpleNamespace(begin=rejected)
    await h.runtime.start()
    try:
        await start_speech(h)
        await wait_complete(h)
        errors = [event for event in h.runtime.admitted_events if event.type == EventType.ERROR]
        assert errors[-1].payload.stage == "turn"
        assert errors[-1].payload.code == "turn_unexpected_error"
        assert "synthetic-private-ownership-detail" not in errors[-1].payload.message
        assert h.completion.await_count == 0
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()


@pytest.mark.asyncio
async def test_final_transcript_after_pause_stops_without_starting_llm(handoff):
    from xymphony_runtime.errors import VoiceExecutionRevoked

    h = handoff

    def paused(*_):
        raise VoiceExecutionRevoked("paused")

    h.runtime._turn_boundary = SimpleNamespace(begin=paused)
    await h.runtime.start()
    try:
        await start_speech(h)
        await wait_complete(h)
        errors = [e for e in h.runtime.admitted_events if e.type == EventType.ERROR]
        assert errors[-1].payload.code == "voice_session_stopped"
        assert errors[-1].payload.failure_category == "paused"
        assert h.completion.await_count == 0
        assert not h.tts.requests
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()


@pytest.mark.asyncio
async def test_rapid_connection_starts_remain_limited_before_sdk_creation(handoff):
    provider = handoff.runtime._stt_provider
    for _ in range(5):
        await provider._admit_start()
    with pytest.raises(ProviderError) as rejected:
        await provider._admit_start()
    assert rejected.value.category == "session_start_rate"
    assert rejected.value.retry_after_seconds > 0
    assert not handoff.clients


async def test_current_runtime_eight_turns_one_sdk_connection(handoff):
    h = handoff
    p = h.runtime._stt_provider
    admission = p.start_admission = AsyncMock()
    await h.runtime.start()
    try:
        for _ in range(8):
            await start_speech(h)
            await wait_complete(h)
        assert len(h.clients) == 1 and admission.await_count == 1
        assert h.completion.await_count == 8
        assert len(h.repository.list_messages(h.runtime.context.session_id)) == 16
        assert not h.clients[0].closed
    finally:
        await h.runtime.stop()
        await h.runtime.aclose()
    assert h.clients[0].closed and not p._active
