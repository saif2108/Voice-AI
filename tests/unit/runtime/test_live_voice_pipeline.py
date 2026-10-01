"""Tests for live voice pipeline.

Covers in-call STT finalization, consecutive turns, and teardown resilience.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config
from tests.unit.runtime.voice_helpers import make_voice_bridge, make_voice_runtime

from xymphony_contracts.enums import EventType
from xymphony_contracts.llm import LLMRole, LLMToolCall
from xymphony_contracts.provider import CancellationToken
from xymphony_contracts.stt import STTAudioFrame, STTRequest, STTTranscriptChunk
from xymphony_providers.fake_llm import FakeLLMProvider, FakeLLMResponse
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_runtime import RetrievalResult, RuntimeMediaBridge
from xymphony_runtime.turn import RuntimeTurnLifecycleState
from xymphony_tools import Tool, ToolRegistry


class _StreamingSTTProvider:
    provider_key = "fake"

    def __init__(self, turns_chunks: list[list[STTTranscriptChunk]]) -> None:
        self._turns_chunks = turns_chunks
        self._call_count = 0
        self.received_frames: list[STTAudioFrame] = []

    async def transcribe(
        self,
        request: STTRequest,
        audio: AsyncIterator[STTAudioFrame],
        *,
        cancel: CancellationToken,
    ) -> AsyncIterator[STTTranscriptChunk]:
        idx = self._call_count
        self._call_count += 1
        chunks = self._turns_chunks[idx] if idx < len(self._turns_chunks) else []

        async def _drain_audio() -> None:
            async for frame in audio:
                self.received_frames.append(frame)

        drain_task = asyncio.create_task(_drain_audio())
        try:
            for chunk in chunks:
                await asyncio.sleep(0.01)
                if cancel.cancelled:
                    return
                yield chunk
            await drain_task
        finally:
            if not drain_task.done():
                drain_task.cancel()


def _turn_is_completed(bridge: RuntimeMediaBridge, turn_index: int = 0) -> bool:
    return bridge.runtime.turns[turn_index].state == RuntimeTurnLifecycleState.COMPLETED


@pytest.mark.asyncio
async def test_live_speech_processing_runs_during_active_connection() -> None:
    """VAD speech-end finalizes STT, LLM, TTS, and publication while connected."""
    stt = _StreamingSTTProvider([
        [
            STTTranscriptChunk(text="what time", is_final=True),
            STTTranscriptChunk(text="is it", is_final=True),
        ]
    ])
    llm = FakeLLMProvider(chunks=["it is noon"])
    tts = FakeTTSProvider(chunks=["chunk-1"], chunk_audio={"chunk-1": b"\x10\x20" * 80})
    runtime = make_voice_runtime(
        stt_provider=stt,  # type: ignore[arg-type]
        llm_provider=llm,
        tts_provider=tts,
    )
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0.01)

    # 1. Transport emits STARTED when user track joins
    await transport.simulate_audio_input_started("browser-user")
    # 2. Audio frame arrives
    await transport.simulate_audio_frame("browser-user", b"\x01\x02" * 80, duration_ms=20)

    # An STT end-of-turn interim/final event is not sufficient to split the audio
    # interval: the transport's silence VAD is the authoritative boundary.
    await asyncio.sleep(0.03)
    assert len(bridge.runtime.turns) == 1
    assert not _turn_is_completed(bridge)
    await transport.simulate_audio_input_ended("browser-user")
    # Wait for turn pipeline to complete
    await asyncio.sleep(0.05)

    turn = bridge.runtime.turns[0]
    assert turn.state == RuntimeTurnLifecycleState.COMPLETED
    assert any(e.type == EventType.USER_SPEECH_ENDED for e in bridge.runtime_events)
    assert any(e.type == EventType.TRANSCRIPT_FRAME for e in bridge.runtime_events)
    assert any(e.type == EventType.LLM_RESPONSE for e in bridge.runtime_events)
    assert any(e.type == EventType.TTS_CHUNK for e in bridge.runtime_events)
    assert llm.requests[0].messages[0].content == "what time is it"
    assert len(bridge.published_output_frames) == 1

    await bridge.shutdown()
    await run_task


@pytest.mark.asyncio
async def test_subsequent_turn_requires_new_speech_boundary() -> None:
    """An open audio track cannot start turns until VAD detects new speech."""
    stt = _StreamingSTTProvider([
        [STTTranscriptChunk(text="first query", is_final=True)],
        [STTTranscriptChunk(text="second query", is_final=True)],
    ])
    runtime = make_voice_runtime(stt_provider=stt)  # type: ignore[arg-type]
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0.01)

    # Turn 1
    await transport.simulate_audio_input_started("browser-user")
    await transport.simulate_audio_frame("browser-user", b"\x01", duration_ms=20)
    await asyncio.sleep(0.05)
    assert not _turn_is_completed(bridge)
    await transport.simulate_audio_input_ended("browser-user")
    await asyncio.sleep(0.05)
    assert bridge.runtime.turns[0].state == RuntimeTurnLifecycleState.COMPLETED

    # Silence/audio without a new VAD start cannot create another STT session.
    await transport.simulate_audio_frame("browser-user", b"\x02", duration_ms=20)
    await asyncio.sleep(0.05)
    assert len(bridge.runtime.turns) == 1

    # Turn 2 starts only after transport reports a new speech interval.
    await transport.simulate_audio_input_started("browser-user")
    await transport.simulate_audio_frame("browser-user", b"\x02", duration_ms=20)
    await transport.simulate_audio_input_ended("browser-user")
    await asyncio.sleep(0.05)
    assert len(bridge.runtime.turns) == 2
    assert bridge.runtime.turns[1].state == RuntimeTurnLifecycleState.COMPLETED

    await bridge.shutdown()
    await run_task


@pytest.mark.asyncio
async def test_audio_input_end_finalizes_before_disconnect_and_duplicate_end_is_safe() -> None:
    """Speech-end closes the turn; a later transport end remains harmless."""
    stt = _StreamingSTTProvider([
        [STTTranscriptChunk(text="hello", is_final=True)],
    ])
    runtime = make_voice_runtime(stt_provider=stt)  # type: ignore[arg-type]
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0.01)

    await transport.simulate_audio_input_started("browser-user")
    await transport.simulate_audio_frame("browser-user", b"\x01", duration_ms=20)
    await asyncio.sleep(0.05)
    assert not _turn_is_completed(bridge)
    await transport.simulate_audio_input_ended("browser-user")
    await asyncio.sleep(0.05)
    assert bridge.runtime.turns[0].state == RuntimeTurnLifecycleState.COMPLETED

    # Now disconnect emits ENDED:
    await transport.simulate_audio_input_ended("browser-user")
    await asyncio.sleep(0.01)
    # No exception, errors list is empty
    assert len(bridge.errors) == 0

    await bridge.shutdown()
    await run_task


@pytest.mark.asyncio
async def test_voice_transcript_runs_through_rag_context() -> None:
    from tests.unit.runtime.test_rag_retrieval import FakeRetriever

    retriever = FakeRetriever(
        results=[
            RetrievalResult(
                content="The verified code is ORCHID-FJORD-482.",
                score=0.99,
                document_id="test-document",
                chunk_id="test-chunk",
            )
        ]
    )
    llm = FakeLLMProvider(chunks=["ORCHID-FJORD-482"])
    runtime = make_voice_runtime(
        llm_provider=llm,
        stt_chunks=[STTTranscriptChunk(text="What is the verified code?", is_final=True)],
        retriever=retriever,
    )
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)

    await transport.simulate_speech_utterance("browser-user", b"\x01\x02" * 160, duration_ms=20)
    await asyncio.sleep(0.02)

    assert retriever.last_query == "What is the verified code?"
    assert "ORCHID-FJORD-482" in llm.requests[0].system
    assert bridge.runtime.turns[0].state == RuntimeTurnLifecycleState.COMPLETED

    await bridge.shutdown()
    await run_task


@pytest.mark.asyncio
async def test_voice_transcript_executes_tool_before_final_response() -> None:
    def calculate(expression: str) -> dict[str, int]:
        assert expression == "(19 * 17) + 4"
        return {"result": 19 * 17 + 4}

    registry = ToolRegistry()
    registry.register(
        Tool(
            name="calculate",
            description="Evaluate arithmetic expressions",
            parameters={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
            handler=calculate,
        )
    )
    llm = FakeLLMProvider(
        responses=[
            FakeLLMResponse(
                chunks=[],
                tool_calls=(
                    LLMToolCall(
                        id="voice-calc-1",
                        name="calculate",
                        arguments='{"expression":"(19 * 17) + 4"}',
                    ),
                ),
            ),
            FakeLLMResponse(chunks=["327"]),
        ]
    )
    runtime = make_voice_runtime(
        llm_provider=llm,
        stt_chunks=[STTTranscriptChunk(text="What is (19 * 17) + 4?", is_final=True)],
        tool_registry=registry,
    )
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)

    await transport.simulate_speech_utterance("browser-user", b"\x01\x02" * 160, duration_ms=20)
    await asyncio.sleep(0.02)

    assert len(llm.requests) == 2
    assert bridge.runtime.turns[0].state == RuntimeTurnLifecycleState.COMPLETED
    tool_result = next(
        message for message in llm.requests[1].messages if message.role == LLMRole.TOOL
    )
    assert tool_result.content == '{"result": 327}'
    assert any(event.type == EventType.LLM_RESPONSE for event in bridge.runtime_events)

    await bridge.shutdown()
    await run_task


@pytest.mark.asyncio
async def test_teardown_cancels_background_tasks_cleanly() -> None:
    """Bridge teardown cancels all pending background tasks cleanly."""
    runtime = make_voice_runtime()
    bridge, _, transport = make_voice_bridge(runtime=runtime)
    run_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0.01)

    # Spawn a slow background task tracked by bridge
    async def _slow_task() -> None:
        await asyncio.sleep(10)

    bridge._track_task(asyncio.create_task(_slow_task()))  # noqa: SLF001

    await bridge.shutdown()
    await run_task
    assert len(bridge._background_tasks) == 0  # noqa: SLF001
