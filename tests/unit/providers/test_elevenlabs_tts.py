"""ElevenLabs TTS adapter normalization tests (mocked stream, no network)."""

from __future__ import annotations

import pytest

from xymphony_contracts.provider import ProviderErrorCode
from xymphony_contracts.tts import TTSRequest
from xymphony_providers.elevenlabs_tts import (
    ElevenLabsTTSProvider,
    _default_stream_factory,
    _normalize_elevenlabs_error,
)
from xymphony_runtime.cancellation import EventCancellationToken

_SECRET = "secret-api-key-do-not-log"


class _MockStream:
    def __init__(self, chunks: list[bytes] | None = None) -> None:
        self._chunks = chunks or [b"\x00\x01", b"\x00\x02"]

    def __iter__(self):
        return iter(self._chunks)


@pytest.mark.asyncio
async def test_elevenlabs_adapter_normalizes_stream_chunks() -> None:
    resolved_voices: list[str] = []

    def stream_factory(_key: str, request: TTSRequest) -> _MockStream:
        resolved_voices.append(request.voice_ref)
        return _MockStream()

    provider = ElevenLabsTTSProvider(
        api_key=_SECRET,
        default_voice_ref="configured-elevenlabs-voice",
        stream_factory=stream_factory,
    )
    request = TTSRequest(
        provider_key="elevenlabs",
        voice_ref="voice_default",
        text="hello",
    )
    chunks = [chunk async for chunk in provider.stream(request, cancel=EventCancellationToken())]
    assert resolved_voices == ["configured-elevenlabs-voice"]
    assert len(chunks) == 3
    assert chunks[0].is_final is False
    assert chunks[-1].is_final is True
    resolved = provider.resolve_output_audio(chunks[0].audio_ref)
    assert resolved is not None
    assert resolved.data == b"\x00\x01"


def test_normalize_auth_error_does_not_leak_key() -> None:
    normalized = _normalize_elevenlabs_error(Exception(f"401 unauthorized {_SECRET}"))
    assert normalized.code == ProviderErrorCode.AUTH
    assert _SECRET not in normalized.message


def test_provider_requires_api_key() -> None:
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        ElevenLabsTTSProvider(api_key="", default_voice_ref="voice_default")


@pytest.mark.asyncio
async def test_default_stream_factory_requests_clearer_speech(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeTextToSpeech:
        async def stream(self, **kwargs: object):
            captured.update(kwargs)
            yield b"pcm"

    class FakeElevenLabs:
        def __init__(self, *, api_key: str, timeout: float, httpx_client) -> None:
            assert api_key == _SECRET
            assert timeout == 20
            captured["http_client"] = httpx_client
            self.text_to_speech = FakeTextToSpeech()

    monkeypatch.setattr("elevenlabs.client.AsyncElevenLabs", FakeElevenLabs)
    request = TTSRequest(
        provider_key="elevenlabs",
        voice_ref="voice-id",
        text="hello",
        params={"speed": 0.85, "language_code": "hi"},
    )

    assert [data async for data in _default_stream_factory(_SECRET, request)] == [b"pcm"]
    voice_settings = captured["voice_settings"]
    assert voice_settings.speed == 0.85
    assert captured["language_code"] == "hi"
    assert captured["http_client"].is_closed
    stream = _default_stream_factory(_SECRET, request)
    assert await anext(stream) == b"pcm"
    await stream.aclose()
    assert captured["http_client"].is_closed
