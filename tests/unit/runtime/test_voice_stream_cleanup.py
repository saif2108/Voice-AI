"""Turn cancellation must release providers and already queued speaker audio."""

import asyncio

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config, make_bridge
from tests.unit.runtime.voice_helpers import make_voice_runtime

from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_contracts.stt import STTTranscriptChunk
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import RuntimeInput


@pytest.mark.parametrize("stage", ["stt", "tts"])
async def test_handled_voice_provider_failure_is_not_recorded_as_success(stage):
    class Recorder:
        def __init__(self):
            self.items = []

        def record(self, summary):
            self.items.append(summary)

    error = ProviderError(
        code=ProviderErrorCode.RATE_LIMIT,
        message="Synthetic provider capacity rejection",
        provider_key="fake",
        retryable=True,
    )
    runtime = make_voice_runtime(
        stt_fail_with=error if stage == "stt" else None,
        tts_provider=FakeTTSProvider(fail_with=error) if stage == "tts" else None,
    )
    recorder = Recorder()
    runtime._operation_recorder = recorder
    await runtime.start()
    try:
        await runtime.handle_input(RuntimeInput.user_speech_started())
        task = runtime._stt_tasks[runtime.current_turn_id]
        await runtime.handle_input(RuntimeInput.user_speech_ended())
        await task
        summary = next(
            item
            for item in recorder.items
            if item.kind == ("stt.transcribe" if stage == "stt" else "tts.synthesize")
        )
        assert summary.status == "error"
        assert summary.error_code == "rate_limit"
    finally:
        await runtime.stop()


async def test_stt_task_cannot_finish_before_early_return_cleanup_completes():
    closing, release = asyncio.Event(), asyncio.Event()

    class Provider(FakeSTTProvider):
        async def transcribe(self, request, audio, *, cancel):
            try:
                await anext(audio)
                cancel.cancel()
                yield STTTranscriptChunk(text="late transcript", is_final=True)
            finally:
                closing.set()
                await release.wait()

    runtime = make_voice_runtime(stt_provider=Provider())
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    task = runtime._stt_tasks[runtime.current_turn_id]
    await runtime.handle_input(RuntimeInput.audio_frame(bytes(640), duration_ms=20))
    try:
        await asyncio.wait_for(closing.wait(), 1)
        assert not task.done()
    finally:
        release.set()
        await task
        await runtime.stop()


async def test_real_barge_in_event_clears_queued_output():
    class Transport(FakeMediaTransport):
        def __init__(self):
            super().__init__()
            self.clears = 0

        def clear_audio_output(self):
            self.clears += 1

    transport = Transport()
    bridge = make_bridge(transport=transport, runtime=make_voice_runtime())
    task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        await transport.simulate_audio_input_started("synthetic-browser")
        await transport.simulate_audio_input_started("synthetic-browser")
        assert transport.clears == 1
    finally:
        await bridge.shutdown()
        await task
