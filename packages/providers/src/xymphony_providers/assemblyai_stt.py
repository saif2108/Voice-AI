"""AssemblyAI STT adapter. Uses official SDK; credentials from configuration only."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Any, Protocol

from xymphony_contracts.provider import CancellationToken, ProviderError, ProviderErrorCode
from xymphony_contracts.stt import STTAudioFrame, STTRequest, STTTranscriptChunk

_ASSEMBLYAI_PROVIDER_KEY = "assemblyai"
_ASSEMBLYAI_MIN_CHUNK_MS = 50
_ASSEMBLYAI_TARGET_CHUNK_MS = 100
_CONNECT_TIMEOUT_SECONDS = 15.0


class _StreamingSession(Protocol):
    async def start(self, *, model: str, sample_rate_hz: int) -> None: ...

    async def send(self, frame: STTAudioFrame) -> None: ...

    async def finish(self) -> None: ...

    def transcripts(self) -> AsyncIterator[STTTranscriptChunk]: ...

    async def close(self) -> None: ...


SessionFactory = Callable[[str], _StreamingSession]


class AssemblyAISTTProvider:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        session_factory: SessionFactory | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("ASSEMBLYAI_API_KEY is required for AssemblyAI STT provider")
        self._api_key = api_key
        self._model = model
        self._session_factory = session_factory or _default_session_factory

    @property
    def provider_key(self) -> str:
        return _ASSEMBLYAI_PROVIDER_KEY

    async def transcribe(
        self,
        request: STTRequest,
        audio: AsyncIterator[STTAudioFrame],
        *,
        cancel: CancellationToken,
    ) -> AsyncIterator[STTTranscriptChunk]:
        model = request.model or self._model
        session = self._session_factory(self._api_key)
        if isinstance(session, _AssemblyAISession):
            session.language = request.language.split("-")[0].lower()
        sample_rate_hz = 16_000
        send_task: asyncio.Task[None] | None = None
        send_error: BaseException | None = None

        async def _send_audio() -> None:
            nonlocal send_error
            buffer: bytearray = bytearray()
            buffered_duration_ms = 0
            buffered_sample_rate_hz = sample_rate_hz
            buffered_channels = 1
            try:
                async for frame in audio:
                    if cancel.cancelled:
                        return

                    if not buffer:
                        buffered_sample_rate_hz = frame.sample_rate_hz
                        buffered_channels = frame.channels

                    buffer.extend(frame.data)
                    buffered_duration_ms += frame.duration_ms

                    if buffered_duration_ms >= _ASSEMBLYAI_TARGET_CHUNK_MS:
                        await session.send(
                            STTAudioFrame(
                                data=bytes(buffer),
                                sample_rate_hz=buffered_sample_rate_hz,
                                channels=buffered_channels,
                                duration_ms=buffered_duration_ms,
                            )
                        )
                        buffer.clear()
                        buffered_duration_ms = 0

                if buffered_duration_ms >= _ASSEMBLYAI_MIN_CHUNK_MS and not cancel.cancelled:
                    await session.send(
                        STTAudioFrame(
                            data=bytes(buffer),
                            sample_rate_hz=buffered_sample_rate_hz,
                            channels=buffered_channels,
                            duration_ms=buffered_duration_ms,
                        )
                    )
                await session.finish()
            except BaseException as exc:
                send_error = exc
                if hasattr(session, "_queue"):
                    await session._queue.put(None)
                raise

        try:
            await asyncio.wait_for(
                session.start(model=model, sample_rate_hz=sample_rate_hz), _CONNECT_TIMEOUT_SECONDS
            )
            send_task = asyncio.create_task(_send_audio())

            async for chunk in session.transcripts():
                if cancel.cancelled:
                    return
                yield chunk

            if send_task is not None:
                await send_task
        except ProviderError:
            raise
        except Exception as exc:
            raise _normalize_assemblyai_error(exc) from exc
        finally:
            if send_task is not None and not send_task.done():
                send_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await send_task
            # Closing must survive cancellation of the turn that owns this stream.
            # Otherwise a new utterance can open while the old socket is still live.
            cleanup = asyncio.create_task(session.close())
            try:
                await asyncio.wait_for(asyncio.shield(cleanup), 10)
            except asyncio.CancelledError:
                await asyncio.wait_for(asyncio.shield(cleanup), 10)
                raise
            finally:
                if not cleanup.done():
                    cleanup.cancel()
                    await asyncio.gather(cleanup, return_exceptions=True)


class _AssemblyAISession:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._queue: asyncio.Queue[STTTranscriptChunk | ProviderError | None] = asyncio.Queue()
        self._client: Any = None
        self._connected = False
        self.language = ""

    async def start(self, *, model: str, sample_rate_hz: int) -> None:
        from assemblyai.streaming.v3 import (
            AsyncRealTimeTranscriber,
            RealTimeEvents,
            RealTimeParameters,
            RealTimeTranscriberOptions,
        )

        speech_model = _resolve_speech_model(model)

        self._client = AsyncRealTimeTranscriber(
            RealTimeTranscriberOptions(connect_timeout=15, max_connection_retries=0),
            api_key=self._api_key,
        )

        async def on_turn(_client: Any, event: Any) -> None:
            text = getattr(event, "transcript", "") or ""
            if not text:
                return
            is_final = bool(getattr(event, "end_of_turn", False))
            await self._queue.put(
                STTTranscriptChunk(
                    text=text,
                    is_final=is_final,
                    start_ms=int(getattr(event, "start_ms", 0) or 0),
                    end_ms=int(getattr(event, "end_ms", 0) or 0),
                    confidence=_optional_confidence(event),
                )
            )

        async def on_error(_client: Any, event: Any) -> None:
            message = (
                getattr(event, "message", None)
                or getattr(event, "error", None)
                or (str(event) if isinstance(event, (BaseException, str)) else "provider error")
            )
            # SDK callbacks run in their own task. Queue the error so the
            # runtime consumer receives it instead of silently ending STT.
            await self._queue.put(_normalize_assemblyai_error(Exception(str(message))))

        self._client.on(RealTimeEvents.Turn, on_turn)
        self._client.on(RealTimeEvents.Error, on_error)
        await self._client.connect(
            RealTimeParameters(
                speech_model=speech_model,
                sample_rate=sample_rate_hz,
                language_codes=[self.language] if self.language else None,
            )
        )
        self._connected = True

    async def send(self, frame: STTAudioFrame) -> None:
        if self._client is None or not self._connected:
            raise ProviderError(
                code=ProviderErrorCode.PROVIDER,
                message="stt session not connected",
                provider_key=_ASSEMBLYAI_PROVIDER_KEY,
                retryable=False,
            )
        await self._client.stream(frame.data)

    async def finish(self) -> None:
        if self._client is not None and self._connected:
            await self._client.disconnect(terminate=True)
            self._connected = False
        await self._queue.put(None)

    async def transcripts(self) -> AsyncIterator[STTTranscriptChunk]:
        while True:
            chunk = await self._queue.get()
            if chunk is None:
                return
            if isinstance(chunk, ProviderError):
                raise chunk
            yield chunk

    async def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            # SDK disconnect also releases its HTTP pool after a failed connect.
            # finish() owns graceful termination and final transcripts. Cleanup
            # must close immediately, not wait for a second server termination.
            await client.disconnect(terminate=False)
        self._connected = False


def _default_session_factory(api_key: str) -> _StreamingSession:
    return _AssemblyAISession(api_key)


def _resolve_speech_model(model: str) -> Any:
    from assemblyai.streaming.v3 import SpeechModel

    aliases = {
        "universal-streaming": SpeechModel.universal_3_5_pro,
    }
    if model in aliases:
        return aliases[model]
    try:
        return SpeechModel(model)
    except ValueError:
        return SpeechModel.universal_3_5_pro


def _optional_confidence(event: Any) -> float | None:
    value = getattr(event, "confidence", None)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_assemblyai_error(exc: Exception) -> ProviderError:
    message = str(exc).lower()
    # AssemblyAI prefixes concurrency errors with "Unauthorized Connection".
    # Account capacity is not an invalid API key.
    if "429" in message or "rate limit" in message or "too many concurrent" in message:
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="Speech recognition account is at its concurrent-session limit",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    if "401" in message or "unauthorized" in message or "authentication" in message:
        return ProviderError(
            code=ProviderErrorCode.AUTH,
            message="authentication failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=False,
        )
    if isinstance(exc, TimeoutError) or "timeout" in message or "connection" in message:
        return ProviderError(
            code=ProviderErrorCode.TIMEOUT,
            message="connection failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    return ProviderError(
        code=ProviderErrorCode.UNKNOWN,
        message="Speech recognition provider failed",
        provider_key=_ASSEMBLYAI_PROVIDER_KEY,
        retryable=False,
    )
