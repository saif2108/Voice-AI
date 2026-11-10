"""A failed or prematurely finalized voice turn must not poison the next."""

import asyncio
import time

import pytest
from tests.unit.runtime.pipeline_helpers import make_pipeline_runtime
from tests.unit.runtime.test_agent_runtime_stt import runtime_context, stt_config

from xymphony_contracts.enums import EventType
from xymphony_contracts.tts import TTSRequest
from xymphony_providers.elevenlabs_tts import ElevenLabsTTSProvider
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_runtime import AgentRuntime, RuntimeInput
from xymphony_runtime.cancellation import EventCancellationToken
from xymphony_runtime.turn import RuntimeTurnLifecycleState


@pytest.mark.asyncio
async def test_unexpected_llm_failure_does_not_poison_next_turn():
    class FailOnce(FakeLLMProvider):
        failed = False

        async def stream(self, request, *, cancel):
            if not self.failed:
                self.failed = True
                raise RuntimeError("unexpected SDK failure")
            async for chunk in super().stream(request, cancel=cancel):
                yield chunk

    runtime = make_pipeline_runtime(llm_provider=FailOnce(chunks=["Recovered"]))
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("first"))
    assert runtime.turns[0].state == RuntimeTurnLifecycleState.FAILED
    assert runtime.current_turn_id is None
    # An unknown SDK failure is not safe for automatic replay. A deliberate
    # new turn remains possible after the failed turn has settled.
    assert not next(
        event for event in runtime.admitted_events if event.type == EventType.ERROR
    ).payload.retryable
    for text in [
        "Hello",
        "RAG question",
        "Another question",
        "Short",
        "A longer question",
        "After pause",
    ]:
        await runtime.handle_input(RuntimeInput.text_input(text))
        assert runtime.current_turn_id is None
        assert runtime.turns[-1].state == RuntimeTurnLifecycleState.COMPLETED


@pytest.mark.asyncio
async def test_late_speech_end_and_stt_failure_cleanup():
    class FailOnce(FakeSTTProvider):
        failed = False

        async def transcribe(self, request, audio, *, cancel):
            if not self.failed:
                self.failed = True
                raise RuntimeError("unexpected STT SDK failure")
            async for chunk in super().transcribe(request, audio, cancel=cancel):
                yield chunk

    runtime = AgentRuntime(runtime_context(), stt_provider=FailOnce(), stt_config=stt_config())
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await asyncio.sleep(0)
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.turns[0].state == RuntimeTurnLifecycleState.FAILED
    assert runtime._stt_tasks == {} and runtime._stt_audio_queues == {}
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await runtime.handle_input(RuntimeInput.audio_frame(b"\x00\x01", duration_ms=10))
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.turns[-1].state == RuntimeTurnLifecycleState.COMPLETED
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.current_turn_id is None


@pytest.mark.asyncio
async def test_blocking_elevenlabs_iterator_does_not_block_event_loop():
    def stream_factory(key, request):
        time.sleep(0.04)
        yield b"\x00\x01"

    provider = ElevenLabsTTSProvider(
        api_key="test", default_voice_ref="voice", stream_factory=stream_factory
    )
    stream = provider.stream(
        TTSRequest(provider_key="elevenlabs", voice_ref="voice", text="Hello"),
        cancel=EventCancellationToken(),
    )
    pending = asyncio.create_task(anext(stream))
    await asyncio.sleep(0.01)
    assert not pending.done()
    await pending
    await stream.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["llm", "tts"])
async def test_stage_timeout_recovers_for_next_turn(monkeypatch, stage):
    monkeypatch.setattr(f"xymphony_runtime.runtime._{stage.upper()}_STAGE_TIMEOUT_SECONDS", 0.01)
    llm = FakeLLMProvider(chunks=["Recovered"], delay_seconds=1 if stage == "llm" else 0)
    tts = FakeTTSProvider(delay_seconds=1 if stage == "tts" else 0)
    runtime = make_pipeline_runtime(llm_provider=llm, tts_provider=tts)
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("timeout"))
    assert runtime.turns[-1].error_code == f"{stage}_timeout"
    assert runtime.current_turn_id is None
    assert runtime._llm_cancel_tokens == {} and runtime._tts_cancel_tokens == {}
    llm.delay_seconds = tts.delay_seconds = 0
    await runtime.handle_input(RuntimeInput.text_input("retry"))
    assert runtime.turns[-1].state == RuntimeTurnLifecycleState.COMPLETED


@pytest.mark.asyncio
async def test_stt_finalization_timeout_recovers(monkeypatch):
    monkeypatch.setattr("xymphony_runtime.runtime._STT_FINALIZE_TIMEOUT_SECONDS", 0.01)
    provider = FakeSTTProvider(delay_seconds=1)
    runtime = AgentRuntime(runtime_context(), stt_provider=provider, stt_config=stt_config())
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.turns[-1].error_code == "stt_timeout"
    assert runtime.current_turn_id is None
    assert runtime._stt_tasks == {} and runtime._stt_audio_queues == {}
    provider.delay_seconds = 0
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.turns[-1].state == RuntimeTurnLifecycleState.COMPLETED


@pytest.mark.asyncio
async def test_cancel_wakes_stt_waiting_for_audio_and_releases_stream():
    class ClosingSTT(FakeSTTProvider):
        closed = False

        async def transcribe(self, request, audio, *, cancel):
            try:
                async for chunk in super().transcribe(request, audio, cancel=cancel):
                    yield chunk
            finally:
                self.closed = True

    provider = ClosingSTT()
    runtime = AgentRuntime(runtime_context(), stt_provider=provider, stt_config=stt_config())
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await asyncio.sleep(0)
    await runtime.handle_input(RuntimeInput.cancel_turn())
    await asyncio.gather(*tuple(runtime._settlement_tasks))
    assert provider.closed
    assert runtime._stt_tasks == {} and runtime._stt_cancel_tokens == {}
    await runtime.handle_input(RuntimeInput.user_speech_started())
    await runtime.handle_input(RuntimeInput.user_speech_ended())
    assert runtime.turns[-1].state == RuntimeTurnLifecycleState.COMPLETED
