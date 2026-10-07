"""ElevenLabs TTS adapter. Uses official SDK; credentials from configuration only."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterable
from contextlib import aclosing
from typing import Any

import httpx

from xymphony_contracts.provider import CancellationToken, ProviderError, ProviderErrorCode
from xymphony_contracts.tts import TTSOutputAudioFrame, TTSRequest, TTSStreamChunk

_ELEVENLABS_PROVIDER_KEY = "elevenlabs"
_DEFAULT_OUTPUT_SAMPLE_RATE_HZ = 16_000
_DEFAULT_OUTPUT_CHANNELS = 1


StreamFactory = Callable[[str, TTSRequest], Iterable[bytes]]


class ElevenLabsTTSProvider:
    def __init__(
        self,
        *,
        api_key: str,
        default_voice_ref: str,
        stream_factory: StreamFactory | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("ELEVENLABS_API_KEY is required for ElevenLabs TTS provider")
        self._api_key = api_key
        self._default_voice_ref = default_voice_ref
        self._stream_factory = stream_factory
        self._chunk_audio: dict[str, bytes] = {}
        self._chunk_audio_bytes = 0

    @property
    def provider_key(self) -> str:
        return _ELEVENLABS_PROVIDER_KEY

    def resolve_output_audio(self, audio_ref: str) -> TTSOutputAudioFrame | None:
        data = self._chunk_audio.pop(audio_ref, None)
        if data is None:
            return None
        self._chunk_audio_bytes -= len(data)
        bytes_per_sample = 2 * _DEFAULT_OUTPUT_CHANNELS
        duration_ms = max(1, len(data) // bytes_per_sample * 1000 // _DEFAULT_OUTPUT_SAMPLE_RATE_HZ)
        return TTSOutputAudioFrame(
            data=data,
            sample_rate_hz=_DEFAULT_OUTPUT_SAMPLE_RATE_HZ,
            channels=_DEFAULT_OUTPUT_CHANNELS,
            duration_ms=duration_ms,
        )

    async def stream(
        self,
        request: TTSRequest,
        *,
        cancel: CancellationToken,
    ) -> AsyncIterator[TTSStreamChunk]:
        voice_ref = (
            self._default_voice_ref
            if request.voice_ref in {"", "voice_default"}
            else request.voice_ref
        )
        self._chunk_audio.clear()
        self._chunk_audio_bytes = 0
        try:
            resolved_request = request.model_copy(update={"voice_ref": voice_ref})
            last_index = -1
            async with aclosing(self._pcm_chunks(resolved_request)) as audio_stream:
                async for chunk_bytes in audio_stream:
                    if cancel.cancelled:
                        return
                    index = last_index + 1
                    audio_ref = f"elevenlabs:{voice_ref}:{index}"
                    if len(self._chunk_audio) >= 128 or (
                        self._chunk_audio_bytes + len(chunk_bytes) > 2 * 1024 * 1024
                    ):
                        raise ProviderError(
                            code=ProviderErrorCode.INVALID_REQUEST,
                            message="Speech audio buffer capacity exceeded",
                            provider_key=self.provider_key,
                            retryable=False,
                        )
                    self._chunk_audio[audio_ref] = chunk_bytes
                    self._chunk_audio_bytes += len(chunk_bytes)
                    last_index = index
                    yield TTSStreamChunk(audio_ref=audio_ref, index=index, is_final=False)
            if cancel.cancelled:
                return
            final_index = max(last_index, 0)
            final_ref = f"elevenlabs:{voice_ref}:{final_index}:final"
            # The terminal marker contains no audio; replaying the last PCM chunk
            # here would duplicate the final syllable at the speaker.
            yield TTSStreamChunk(
                audio_ref=final_ref,
                index=final_index,
                is_final=True,
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise _normalize_elevenlabs_error(exc) from exc

    async def _pcm_chunks(self, request: TTSRequest) -> AsyncGenerator[bytes, None]:
        pending = bytearray()
        async with aclosing(self._audio_chunks(request)) as stream:
            async for data in stream:
                if len(data) > 2 * 1024 * 1024:
                    raise ProviderError(
                        code=ProviderErrorCode.INVALID_REQUEST,
                        message="Speech audio chunk capacity exceeded",
                        provider_key=self.provider_key,
                        retryable=False,
                    )
                pending.extend(data)
                aligned = len(pending) - len(pending) % 2
                # SDK network boundaries are unrelated to PCM sample/frame boundaries.
                # Emit at most one second and carry an incomplete int16 sample forward.
                for offset in range(0, aligned, 32_000):
                    yield bytes(pending[offset : min(offset + 32_000, aligned)])
                del pending[:aligned]
        if pending:
            raise ProviderError(
                code=ProviderErrorCode.INVALID_REQUEST,
                message="Speech audio ended with an incomplete PCM sample",
                provider_key=self.provider_key,
                retryable=False,
            )

    async def _audio_chunks(self, request: TTSRequest) -> AsyncGenerator[bytes, None]:
        if self._stream_factory is None:
            async with aclosing(_default_stream_factory(self._api_key, request)) as stream:
                async for data in stream:
                    yield data
            return
        # Keep the existing synchronous factory injection compatible, off loop.
        sync_stream = iter(await asyncio.to_thread(self._stream_factory, self._api_key, request))
        try:
            while True:
                next_chunk = await asyncio.to_thread(lambda: next(sync_stream, None))
                if next_chunk is None:
                    break
                yield next_chunk
        finally:
            close = getattr(sync_stream, "close", None)
            if callable(close):
                await asyncio.to_thread(close)


async def _default_stream_factory(api_key: str, request: TTSRequest) -> AsyncGenerator[bytes, None]:
    from elevenlabs.client import AsyncElevenLabs
    from elevenlabs.types import VoiceSettings

    voice_ref = request.voice_ref
    model_id = request.params.get("model_id")
    output_format = request.params.get("output_format", "pcm_16000")
    kwargs: dict[str, Any] = {
        "voice_id": voice_ref,
        "text": request.text,
        "output_format": output_format,
    }
    if isinstance(model_id, str) and model_id:
        kwargs["model_id"] = model_id
    language_code = request.params.get("language_code")
    if isinstance(language_code, str) and language_code:
        kwargs["language_code"] = language_code
    speed = request.params.get("speed", 0.85)
    if isinstance(speed, int | float) and not isinstance(speed, bool):
        kwargs["voice_settings"] = VoiceSettings(speed=float(speed))
    # Owning the HTTP client gives cancellation/timeout an explicit cleanup path.
    async with httpx.AsyncClient(timeout=20) as http_client:
        client = AsyncElevenLabs(api_key=api_key, timeout=20, httpx_client=http_client)
        async with aclosing(client.text_to_speech.stream(**kwargs)) as stream:
            async for data in stream:
                yield data


def _normalize_elevenlabs_error(exc: Exception) -> ProviderError:
    message = str(exc).lower()
    if "quota_exceeded" in message:
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="Speech synthesis quota is exhausted; restore provider quota before retrying",
            provider_key=_ELEVENLABS_PROVIDER_KEY,
            retryable=False,
        )
    if "401" in message or "unauthorized" in message or "authentication" in message:
        return ProviderError(
            code=ProviderErrorCode.AUTH,
            message="authentication failed",
            provider_key=_ELEVENLABS_PROVIDER_KEY,
            retryable=False,
        )
    if "429" in message or "rate limit" in message:
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="rate limit exceeded",
            provider_key=_ELEVENLABS_PROVIDER_KEY,
            retryable=True,
        )
    if "timeout" in message or "connection" in message:
        return ProviderError(
            code=ProviderErrorCode.TIMEOUT,
            message="connection failed",
            provider_key=_ELEVENLABS_PROVIDER_KEY,
            retryable=True,
        )
    return ProviderError(
        code=ProviderErrorCode.UNKNOWN,
        message="Speech synthesis provider failed",
        provider_key=_ELEVENLABS_PROVIDER_KEY,
        retryable=False,
    )
