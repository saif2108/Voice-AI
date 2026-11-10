"""Sarvam HTTP streaming with explicit buffered REST compatibility, 16 kHz mono PCM.

Streaming emits aligned 20 ms PCM frames as bytes arrive; streaming=False
retains the buffered base64/WAV endpoint. Requests are never automatically retried:
an ambiguous timeout must not cause duplicate synthesis/billing.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import re
import wave
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from hashlib import sha256
from uuid import uuid4

import httpx

from xymphony_contracts.provider import CancellationToken, ProviderError, ProviderErrorCode
from xymphony_contracts.sarvam import DEFAULT_MODEL, validate_sarvam
from xymphony_contracts.tts import TTSOutputAudioFrame, TTSRequest, TTSStreamChunk

_MAX_AUDIO = 2 * 1024 * 1024
_MAX_RESPONSE = 3 * 1024 * 1024


def _error(code: ProviderErrorCode, message: str, *, retryable: bool = False) -> ProviderError:
    return ProviderError(code=code, message=message, provider_key="sarvam", retryable=retryable)


async def _next_frame(source: AsyncIterator[bytes]) -> bytes:
    return await anext(source)


class SarvamTTSProvider:
    def __init__(
        self,
        *,
        api_key: str,
        pace_override: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("SARVAM_API_KEY is required for Sarvam TTS provider")
        if pace_override is not None and (
            isinstance(pace_override, bool)
            or not math.isfinite(pace_override)
            or not 0.5 <= pace_override <= 2.0
        ):
            raise ValueError("SARVAM_TTS_PACE must be between 0.5 and 2.0")
        self._api_key = api_key
        self._pace_override = pace_override
        self._transport = transport
        self._audio: dict[str, bytes] = {}
        self._audio_bytes = 0

    @property
    def provider_key(self) -> str:
        return "sarvam"

    async def aclose(self) -> None:
        self._audio.clear()
        self._audio_bytes = 0

    def speech_profile(self, request: TTSRequest) -> dict[str, str | float | int]:
        """Immutable effective configuration fingerprint; contains no text or key."""
        profile: dict[str, str | float | int] = {
            "provider": "sarvam",
            "adapter": "sarvam-pcm-v2",
            "model": str(request.params.get("model_id", DEFAULT_MODEL)),
            "voice": request.voice_ref,
            "language": str(request.params.get("language_code", "en-IN")),
            "pace": self._pace_override
            if self._pace_override is not None
            else float(str(request.params.get("speed", 1.0))),
            "sample_rate": 16000,
            "format": "linear16",
            "temperature": float(str(request.params.get("temperature", 0.6))),
            "streaming": str(request.params.get("streaming", True)),
        }
        dictionary = request.params.get("dict_id")
        if isinstance(dictionary, str):
            profile["dictionary_id_sha256"] = sha256(dictionary.encode()).hexdigest()
        profile["digest"] = sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()
        return profile

    def resolve_output_audio(self, audio_ref: str) -> TTSOutputAudioFrame | None:
        data = self._audio.pop(audio_ref, None)
        if data is None:
            return None
        self._audio_bytes -= len(data)
        return TTSOutputAudioFrame(
            data=data,
            sample_rate_hz=16000,
            channels=1,
            duration_ms=max(1, len(data) * 1000 // 32000),
        )

    async def stream(
        self, request: TTSRequest, *, cancel: CancellationToken
    ) -> AsyncIterator[TTSStreamChunk]:
        if cancel.cancelled:
            return
        try:
            validate_sarvam(request.voice_ref, request.params)
            if request.provider_key != self.provider_key or not request.text.strip():
                raise ValueError("Invalid Sarvam request")
        except ValueError:
            raise _error(
                ProviderErrorCode.INVALID_REQUEST, "Invalid Sarvam voice configuration"
            ) from None
        prefix = "sarvam:" + uuid4().hex
        index = 0
        succeeded = False
        try:
            # A per-stream client gives cancellation a concrete socket cleanup path.
            async with httpx.AsyncClient(timeout=20, transport=self._transport) as client:
                remaining = request.text
                while remaining:
                    if cancel.cancelled:
                        return
                    end = min(len(remaining), 2500)
                    if end < len(remaining):
                        # Keep concise replies together. For oversized replies prefer a
                        # complete sentence, preserving punctuation and every character.
                        sentences = [
                            match
                            for match in re.finditer(r"[.!?।](?=\s)", remaining[:end])
                            if match.end() >= end // 2
                        ]
                        boundary = (
                            sentences[-1].end() - 1 if sentences else remaining.rfind(" ", 0, end)
                        )
                        if boundary > 0:
                            end = boundary + 1
                    text, remaining = remaining[:end], remaining[end:]
                    source = (
                        self._stream_pcm(client, request, text)
                        if request.params.get("streaming", True)
                        else self._rest_pcm(client, request, text)
                    )
                    async with aclosing(source):
                        while True:
                            task = asyncio.create_task(_next_frame(source))
                            try:
                                while not task.done():
                                    if cancel.cancelled:
                                        return
                                    await asyncio.wait({task}, timeout=0.05)
                                try:
                                    audio = task.result()
                                except StopAsyncIteration:
                                    break
                            finally:
                                if not task.done():
                                    task.cancel()
                                await asyncio.gather(task, return_exceptions=True)
                            for offset in range(0, len(audio), 640):
                                if cancel.cancelled:
                                    return
                                data = audio[offset : offset + 640]
                                if (
                                    len(self._audio) >= 128
                                    or self._audio_bytes + len(data) > _MAX_AUDIO
                                ):
                                    raise _error(
                                        ProviderErrorCode.INVALID_REQUEST,
                                        "Speech audio buffer capacity exceeded",
                                    )
                                ref = f"{prefix}:{index}"
                                self._audio[ref] = data
                                self._audio_bytes += len(data)
                                yield TTSStreamChunk(audio_ref=ref, index=index)
                                index += 1
            if not cancel.cancelled:
                succeeded = True
                yield TTSStreamChunk(audio_ref=prefix + ":final", index=index, is_final=True)
        except httpx.TimeoutException:
            raise _error(ProviderErrorCode.TIMEOUT, "Sarvam speech synthesis timed out") from None
        except httpx.TransportError:
            raise _error(ProviderErrorCode.PROVIDER, "Sarvam speech service unavailable") from None
        finally:
            if not succeeded:
                # An older stream's delayed finalizer must not erase a newer stream.
                for ref in tuple(self._audio):
                    if ref.startswith(prefix + ":"):
                        self._audio_bytes -= len(self._audio.pop(ref))

    async def _rest_pcm(
        self, client: httpx.AsyncClient, request: TTSRequest, text: str
    ) -> AsyncGenerator[bytes, None]:
        yield await self._convert(client, request, text)

    async def _stream_pcm(
        self, client: httpx.AsyncClient, request: TTSRequest, text: str
    ) -> AsyncGenerator[bytes, None]:
        params = request.params
        body = {
            "text": text,
            "model": params.get("model_id", DEFAULT_MODEL),
            "speaker": request.voice_ref,
            "language_code": params.get("language_code", "en-IN"),
            "pace": (
                self._pace_override if self._pace_override is not None else params.get("speed", 1.0)
            ),
            "temperature": params.get("temperature", 0.6),
            "speech_sample_rate": 16000,
            "output_audio_codec": "linear16",
        }
        if params.get("dict_id") is not None:
            body["dict_id"] = params["dict_id"]
        async with client.stream(
            "POST",
            "https://api.sarvam.ai/text-to-speech/stream",
            headers={"api-subscription-key": self._api_key},
            json=body,
        ) as response:
            self._check_status(response.status_code)
            content_type = response.headers.get("content-type", "").split(";", 1)[0]
            if content_type not in {"audio/pcm", "application/octet-stream"}:
                raise _error(
                    ProviderErrorCode.PROVIDER,
                    "Sarvam returned an unexpected streaming audio format",
                )
            pending = bytearray()
            total = 0
            checked_header = False
            async for part in response.aiter_bytes():
                total += len(part)
                if total > _MAX_AUDIO:
                    raise _error(
                        ProviderErrorCode.PROVIDER, "Sarvam audio response exceeds capacity"
                    )
                pending.extend(part)
                if not checked_header and len(pending) >= 4:
                    checked_header = True
                    if bytes(pending[:4]) in {b"RIFF", b"OggS", b"fLaC"}:
                        raise _error(
                            ProviderErrorCode.PROVIDER, "Sarvam returned a container instead of PCM"
                        )
                while len(pending) >= 640:
                    yield bytes(pending[:640])
                    del pending[:640]
            if not total or len(pending) % 2:
                raise _error(ProviderErrorCode.PROVIDER, "Sarvam returned incomplete speech audio")
            if pending:
                yield bytes(pending)

    @staticmethod
    def _check_status(status: int) -> None:
        if status in {401, 403}:
            raise _error(ProviderErrorCode.AUTH, "Sarvam authentication failed")
        if status in {402, 429}:
            raise _error(ProviderErrorCode.RATE_LIMIT, "Sarvam rate limit or credit limit reached")
        if 400 <= status < 500:
            raise _error(ProviderErrorCode.INVALID_REQUEST, "Sarvam rejected speech configuration")
        if status != 200:
            raise _error(ProviderErrorCode.PROVIDER, "Sarvam speech service unavailable")

    async def _convert(self, client: httpx.AsyncClient, request: TTSRequest, text: str) -> bytes:
        params = request.params
        body = {
            "text": text,
            "model": params.get("model_id", DEFAULT_MODEL),
            "speaker": request.voice_ref,
            "language_code": params.get("language_code", "en-IN"),
            "pace": (
                self._pace_override if self._pace_override is not None else params.get("speed", 1.0)
            ),
            "temperature": params.get("temperature", 0.6),
            "speech_sample_rate": 16000,
            "output_audio_codec": "wav",
        }
        if params.get("dict_id") is not None:
            body["dict_id"] = params["dict_id"]
        async with client.stream(
            "POST",
            "https://api.sarvam.ai/text-to-speech",
            headers={"api-subscription-key": self._api_key},
            json=body,
        ) as response:
            self._check_status(response.status_code)
            data = bytearray()
            async for part in response.aiter_bytes():
                if len(data) + len(part) > _MAX_RESPONSE:
                    raise _error(
                        ProviderErrorCode.PROVIDER, "Sarvam audio response exceeds capacity"
                    )
                data.extend(part)
        try:
            payload = json.loads(data)
            audios = payload["audios"]
            if not isinstance(audios, list) or len(audios) != 1 or not isinstance(audios[0], str):
                raise ValueError
            wav = base64.b64decode(audios[0], validate=True)
            if len(wav) > _MAX_AUDIO:
                raise ValueError
            with wave.open(io.BytesIO(wav), "rb") as reader:
                if (
                    reader.getframerate() != 16000
                    or reader.getnchannels() != 1
                    or reader.getsampwidth() != 2
                    or reader.getcomptype() != "NONE"
                ):
                    raise ValueError
                frames = reader.getnframes()
                pcm = reader.readframes(frames)
                if not pcm or len(pcm) != frames * 2:
                    raise ValueError
                return pcm
        except (ValueError, TypeError, KeyError, wave.Error, EOFError):
            raise _error(
                ProviderErrorCode.PROVIDER, "Sarvam returned invalid speech audio"
            ) from None
