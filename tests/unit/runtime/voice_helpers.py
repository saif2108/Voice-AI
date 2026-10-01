"""Shared helpers for speech→STT→runtime bridge integration tests."""

from __future__ import annotations

from typing import cast

from tests.unit.runtime.pipeline_helpers import (
    pipeline_context,
    pipeline_llm_config,
    pipeline_tts_config,
)

from xymphony_contracts.provider import ProviderError
from xymphony_contracts.stt import STTTranscriptChunk
from xymphony_contracts.tts import TTSOutputAudioResolver
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import (
    AgentRuntime,
    Retriever,
    RuntimeMediaBridge,
    STTRuntimeConfig,
)
from xymphony_tools import ToolRegistry


def make_voice_runtime(
    *,
    llm_provider: FakeLLMProvider | None = None,
    stt_provider: FakeSTTProvider | None = None,
    tts_provider: FakeTTSProvider | None = None,
    llm_chunks: list[str] | None = None,
    stt_chunks: list[STTTranscriptChunk] | None = None,
    stt_delay_seconds: float = 0,
    stt_fail_with: ProviderError | None = None,
    tts_chunks: list[str] | None = None,
    tts_chunk_audio: dict[str, bytes] | None = None,
    tts_delay_seconds: float = 0,
    tool_registry: ToolRegistry | None = None,
    retriever: Retriever | None = None,
) -> AgentRuntime:
    if llm_provider is None:
        llm_provider = FakeLLMProvider(chunks=llm_chunks or ["assistant reply"])
    if stt_provider is None:
        stt_provider = FakeSTTProvider(
            chunks=stt_chunks,
            fail_with=stt_fail_with,
            delay_seconds=stt_delay_seconds,
        )

    resolved_tts = tts_provider
    if resolved_tts is None and (tts_chunks is not None or tts_chunk_audio is not None):
        resolved_tts = FakeTTSProvider(
            chunks=tts_chunks,
            chunk_audio=tts_chunk_audio,
            delay_seconds=tts_delay_seconds,
        )

    return AgentRuntime(
        pipeline_context(),
        llm_provider=llm_provider,
        llm_config=pipeline_llm_config(),
        stt_provider=stt_provider,
        stt_config=STTRuntimeConfig(provider_key="fake", model="fake-model"),
        tts_provider=resolved_tts,
        tts_config=pipeline_tts_config() if resolved_tts is not None else None,
        tool_registry=tool_registry,
        retriever=retriever,
    )


def make_voice_bridge(
    *,
    runtime: AgentRuntime | None = None,
    transport: FakeMediaTransport | None = None,
    stt_provider: FakeSTTProvider | None = None,
    llm_provider: FakeLLMProvider | None = None,
    tts_provider: FakeTTSProvider | None = None,
    llm_chunks: list[str] | None = None,
    stt_chunks: list[STTTranscriptChunk] | None = None,
    stt_delay_seconds: float = 0,
    stt_fail_with: ProviderError | None = None,
    tts_chunks: list[str] | None = None,
    tts_chunk_audio: dict[str, bytes] | None = None,
    tts_delay_seconds: float = 0,
    tool_registry: ToolRegistry | None = None,
    retriever: Retriever | None = None,
) -> tuple[RuntimeMediaBridge, FakeSTTProvider, FakeMediaTransport]:
    stt = stt_provider or FakeSTTProvider(
        chunks=stt_chunks,
        fail_with=stt_fail_with,
        delay_seconds=stt_delay_seconds,
    )
    resolved_runtime = runtime or make_voice_runtime(
        llm_provider=llm_provider,
        stt_provider=stt,
        tts_provider=tts_provider,
        llm_chunks=llm_chunks,
        tts_chunks=tts_chunks,
        tts_chunk_audio=tts_chunk_audio,
        tts_delay_seconds=tts_delay_seconds,
        tool_registry=tool_registry,
        retriever=retriever,
    )
    resolved_transport = transport or FakeMediaTransport()
    runtime_tts_provider = resolved_runtime._tts_provider  # noqa: SLF001
    resolver = (
        cast(TTSOutputAudioResolver, runtime_tts_provider)
        if hasattr(runtime_tts_provider, "resolve_output_audio")
        else None
    )
    return (
        RuntimeMediaBridge(
            runtime=resolved_runtime,
            transport=resolved_transport,
            tts_output_resolver=resolver,
        ),
        stt,
        resolved_transport,
    )
