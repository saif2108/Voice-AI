"""AssemblyAI STT adapter. Uses official SDK; credentials from configuration only."""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections import Counter, deque
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from hashlib import sha256
from threading import Lock
from typing import Any, Protocol
from uuid import uuid4
from weakref import WeakSet

from xymphony_contracts.provider import CancellationToken, ProviderError, ProviderErrorCode
from xymphony_contracts.stt import STTAudioFrame, STTRequest, STTTranscriptChunk

_ASSEMBLYAI_PROVIDER_KEY = "assemblyai"
_ASSEMBLYAI_MIN_CHUNK_MS = 50
_ASSEMBLYAI_TARGET_CHUNK_MS = 100
_CONNECT_TIMEOUT_SECONDS = 15.0
_CLEANUP_TIMEOUT_SECONDS = 10.0
_SENDER_STOP_SECONDS = 1.0
logger = logging.getLogger(__name__)
_counts: Counter[str] = Counter()
_starts: dict[str, deque[float]] = {}
_lock = Lock()
_providers: WeakSet[AssemblyAISTTProvider] = WeakSet()
_quarantined: set[AssemblyAISTTProvider] = set()


def lifecycle_counts() -> dict[str, int]:
    """Process-local counters, never a claim about vendor account connections."""
    with _lock:
        return dict(_counts)


def lifecycle_gauges() -> dict[str, int]:
    # These describe THIS process's managed operations/handles, not account capacity.
    providers = list(_providers)
    return {
        "managed_operations": sum(len(p._active) for p in providers),
        "pending_cleanup": sum(len(p._cleanups) for p in providers),
    }


def _event(name: str, **context: Any) -> None:
    with _lock:
        _counts[name] += 1
    logger.info("assemblyai_lifecycle", extra={"event_type": name, **context})


def _start_limit(retry_after: float) -> ProviderError:
    return ProviderError(
        code=ProviderErrorCode.RATE_LIMIT,
        category="session_start_rate",
        message="Speech session start limit reached. Wait before speaking again.",
        provider_key=_ASSEMBLYAI_PROVIDER_KEY,
        retryable=True,
        retry_after_seconds=max(0.0, retry_after),
    )


async def _settle(task: asyncio.Task[None], seconds: float) -> None:
    """Bound the caller's wait, preserve cancellation, keep teardown independently owned."""
    deadline = asyncio.get_running_loop().time() + seconds
    interrupted = False
    try:
        while not task.done():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError("STT cleanup deadline exceeded")
            try:
                await asyncio.wait_for(asyncio.shield(task), remaining)
            except asyncio.CancelledError:
                if task.cancelled():
                    raise
                interrupted = True
        task.result()
    finally:
        if interrupted:
            raise asyncio.CancelledError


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
        session_starts_per_minute: int = 5,
    ) -> None:
        if not api_key:
            raise ValueError("ASSEMBLYAI_API_KEY is required for AssemblyAI STT provider")
        self._api_key = api_key
        self._account_digest = sha256(api_key.encode()).hexdigest()
        self.cleanup_scope = self._account_digest
        self._model = model
        self._session_factory = session_factory or _default_session_factory
        if session_starts_per_minute < 1:
            raise ValueError("session start limit must be positive")
        self.session_starts_per_minute = session_starts_per_minute
        # Production composition injects account-wide PostgreSQL admission.
        # Explicit test factories perform no provider connection and can inject a limiter.
        self.start_admission: Callable[[], Awaitable[None]] | None = None
        self._real_connections = session_factory is None
        self._active: set[_StreamingSession] = set()
        self._cleanups: dict[_StreamingSession, asyncio.Task[None]] = {}
        self._io_tasks: dict[_StreamingSession, list[asyncio.Task[Any]]] = {}
        self._owners: dict[_StreamingSession, asyncio.Task[Any]] = {}
        self._closed = False
        # A single runtime owns this adapter. Retain only an unleased, healthy
        # SDK connection, keyed by conversation and immutable wire configuration.
        self._idle: tuple[tuple[str, str, str], _AssemblyAISession] | None = None
        self._transcribing = False
        _providers.add(self)

    async def _admit_start(self) -> None:
        if self.start_admission is not None:
            await self.start_admission()
        elif self._real_connections:
            account = sha256(self._api_key.encode()).hexdigest()
            with _lock:
                now = time.monotonic()
                starts = _starts.setdefault(account, deque())
                while starts and starts[0] <= now - 60:
                    starts.popleft()
                if len(starts) >= self.session_starts_per_minute:
                    raise _start_limit(60 - (now - starts[0]))
                starts.append(now)

    def _cleanup(
        self,
        session: _StreamingSession,
        sender: asyncio.Task[None] | None = None,
        reader: asyncio.Task[STTTranscriptChunk] | None = None,
    ) -> asyncio.Task[None]:
        old = self._cleanups.get(session)
        if old is not None:
            return old

        async def teardown() -> None:
            tasks = self._io_tasks.setdefault(
                session, [task for task in (sender, reader) if task is not None]
            )
            for task in tasks:
                if not task.done():
                    task.cancel()
            try:
                if tasks:
                    # A broken sender must never prevent the socket-close attempt.
                    await asyncio.wait(tasks, timeout=_SENDER_STOP_SECONDS)
            finally:
                try:
                    await session.close()
                    if any(not task.done() for task in tasks):
                        raise RuntimeError("STT sender has not stopped")
                finally:
                    for task in tasks:
                        if task.done() and not task.cancelled():
                            task.exception()
            self._active.discard(session)
            self._io_tasks.pop(session, None)
            self._owners.pop(session, None)

        task = asyncio.create_task(teardown(), name="assemblyai-cleanup")
        self._cleanups[session] = task
        _quarantined.add(self)

        def completed(done: asyncio.Task[None]) -> None:
            failed = done.cancelled() or done.exception() is not None
            _event(
                "cleanup_failed" if failed else "cleanup_completed",
                **getattr(session, "context", {}),
            )
            if not failed and self._cleanups.get(session) is done:
                self._cleanups.pop(session, None)
                if not self._cleanups:
                    _quarantined.discard(self)

        task.add_done_callback(completed)
        return task

    @property
    def has_pending_cleanup(self) -> bool:
        return bool(self._cleanups)

    async def _drain_cleanups(self, *, peers: bool = True, deadline: float | None = None) -> None:
        deadline = (
            deadline
            if deadline is not None
            else asyncio.get_running_loop().time() + _CLEANUP_TIMEOUT_SECONDS
        )
        if peers:
            # A replacement runtime must not bypass an old runtime's uncertain close.
            for provider in list(set(_providers) | _quarantined):
                if provider is not self and provider.cleanup_scope == self.cleanup_scope:
                    await provider._drain_cleanups(peers=False, deadline=deadline)
        for session, task in list(self._cleanups.items()):
            if task.done() and (task.cancelled() or task.exception() is not None):
                # Retry only teardown, never connection or recognition.
                self._cleanups.pop(session)
                task = self._cleanup(session)
            try:
                await _settle(task, max(0, deadline - asyncio.get_running_loop().time()))
            except (Exception, asyncio.CancelledError) as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise ProviderError(
                    code=ProviderErrorCode.PROVIDER,
                    category="cleanup_unknown",
                    message="Previous speech cleanup is unconfirmed; wait and reconnect.",
                    provider_key=self.provider_key,
                    retryable=True,
                ) from None

    async def aclose(self) -> None:
        self._closed = True
        self._idle = None
        for owner in list(self._owners.values()):
            if owner is not asyncio.current_task() and not owner.done():
                owner.cancel()
        for session in list(self._active):
            self._cleanup(session)
        await self._drain_cleanups()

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
        if self._transcribing:
            raise ProviderError(
                code=ProviderErrorCode.PROVIDER,
                category="stream_busy",
                message="Speech stream is already in use.",
                provider_key=self.provider_key,
                retryable=True,
            )
        self._transcribing = True
        stream = self._transcribe_turn(request, audio, cancel=cancel)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            try:
                await stream.aclose()
            finally:
                self._transcribing = False

    async def _transcribe_turn(
        self,
        request: STTRequest,
        audio: AsyncIterator[STTAudioFrame],
        *,
        cancel: CancellationToken,
    ) -> AsyncGenerator[STTTranscriptChunk, None]:
        async def next_chunk(source: AsyncIterator[STTTranscriptChunk]) -> STTTranscriptChunk:
            return await anext(source)

        if self._closed:
            raise RuntimeError("STT provider is closed")
        await self._drain_cleanups()
        model = request.model or self._model
        language = request.language.split("-")[0].lower()
        key = (str(request.session_id), model, language)
        idle, self._idle = self._idle, None
        session: _StreamingSession
        reused = False
        if idle is not None:
            idle_key, idle_session = idle
            if idle_key == key and request.session_id is not None and idle_session.reusable:
                session = idle_session
                reused = True
            else:
                self._cleanup(idle_session)
                await self._drain_cleanups()
        if self._closed:
            raise RuntimeError("STT provider is closed")
        if not reused:
            session = self._session_factory(self._api_key)
        self._active.add(session)
        owner = asyncio.current_task()
        if owner is not None:
            self._owners[session] = owner
        context = (
            dict(session.context)
            if reused and isinstance(session, _AssemblyAISession)
            else {"connection_id": str(uuid4()), "model": "configured"}
        )
        if request.session_id:
            context["session_id"] = str(request.session_id)
        if request.turn_id:
            context["turn_id"] = str(request.turn_id)
        if isinstance(session, _AssemblyAISession):
            session.language = language
            session.context = context
        sample_rate_hz = 16_000
        send_task: asyncio.Task[None] | None = None
        reader: asyncio.Task[STTTranscriptChunk] | None = None
        sender_finishing = False
        completed = False
        persistent = isinstance(session, _AssemblyAISession) and request.session_id is not None
        if isinstance(session, _AssemblyAISession):
            session.accepting_turn = True
            session._turn_final = False
            session._sent_audio = False

        async def _send_audio() -> None:
            nonlocal sender_finishing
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
                sender_finishing = True
                if persistent and isinstance(session, _AssemblyAISession):
                    await session.finish_turn()
                else:
                    await session.finish()
            except BaseException:
                raise

        try:
            if cancel.cancelled:
                return
            if isinstance(session, _AssemblyAISession):
                context["model"] = _resolve_speech_model(model).value
            if not reused:
                await self._admit_start()
                _event("connection_attempt", **context)
                await asyncio.wait_for(
                    session.start(model=model, sample_rate_hz=sample_rate_hz),
                    _CONNECT_TIMEOUT_SECONDS,
                )
            else:
                _event("connection_reused", **context)
            send_task = asyncio.create_task(_send_audio())
            self._io_tasks[session] = [send_task]

            transcripts = aiter(session.transcripts())
            while True:
                reader = asyncio.create_task(next_chunk(transcripts))
                self._io_tasks[session] = [send_task, reader]
                if send_task.done():
                    await send_task
                    if cancel.cancelled:
                        return
                waiting = {reader, send_task} if not send_task.done() else {reader}
                await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                if send_task.done():
                    # Observe sender failures without relying on queue capacity.
                    await send_task
                    if cancel.cancelled:
                        return
                try:
                    chunk = await reader
                except StopAsyncIteration:
                    break
                if cancel.cancelled:
                    return
                yield chunk
                if chunk.is_final and isinstance(session, _AssemblyAISession):
                    # AssemblyAI end_of_turn is an utterance boundary, unlike
                    # generic STT segment finals. Release the input reader so
                    # orchestration need not wait for a separate local VAD end.
                    if not sender_finishing:
                        send_task.cancel()
                        done, _ = await asyncio.wait({send_task}, timeout=_SENDER_STOP_SECONDS)
                        if not done:
                            raise TimeoutError("STT input sender did not stop at endpoint")
                        if not send_task.cancelled():
                            await send_task  # Preserve a concurrent sender failure.
                        if not persistent:
                            await asyncio.wait_for(session.finish(), _CLEANUP_TIMEOUT_SECONDS)
                    else:
                        await send_task
                    send_task = None
                    if session._error is not None:
                        raise session._error
                    completed = True
                    break

            if send_task is not None:
                await send_task
        except ProviderError as exc:
            _event("stream_error", failure_category=exc.category, status=exc.status, **context)
            raise
        except asyncio.CancelledError:
            _event("cancelled", **context)
            raise
        except Exception as exc:
            normalized = _normalize_assemblyai_error(exc)
            _event(
                "stream_error",
                failure_category=normalized.category,
                status=normalized.status,
                **context,
            )
            raise normalized from exc
        finally:
            if cancel.cancelled:
                _event("cancelled_by_token", **context)
            failing = sys.exc_info()[0] is not None
            if isinstance(session, _AssemblyAISession):
                session.accepting_turn = False
            if (
                persistent
                and completed
                and not failing
                and not cancel.cancelled
                and not self._closed
                and isinstance(session, _AssemblyAISession)
                and session.reusable
            ):
                # The final callback seals the vendor turn before yielding. No
                # reader/sender may remain attached when returning the lease.
                self._io_tasks.pop(session, None)
                self._owners.pop(session, None)
                self._idle = (key, session)
            else:
                cleanup = self._cleanup(session, send_task, reader)
                try:
                    await _settle(cleanup, _CLEANUP_TIMEOUT_SECONDS)
                except TimeoutError:
                    _event("cleanup_timeout", **context)
                    if not failing:
                        raise ProviderError(
                            code=ProviderErrorCode.TIMEOUT,
                            category="cleanup_unknown",
                            message="Speech connection cleanup is unconfirmed; wait and reconnect.",
                            provider_key=self.provider_key,
                            retryable=True,
                        ) from None
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not failing:
                        raise ProviderError(
                            code=ProviderErrorCode.PROVIDER,
                            category="cleanup_unknown",
                            message="Speech connection cleanup failed; wait and reconnect.",
                            provider_key=self.provider_key,
                            retryable=True,
                        ) from None


class _AssemblyAISession:
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._queue: asyncio.Queue[STTTranscriptChunk | ProviderError | None] = asyncio.Queue(64)
        self._overflow = False
        self._client: Any = None
        self._connected = False
        self.language = ""
        self.context: dict[str, Any] = {}
        self._error: ProviderError | None = None
        self._disconnect_lock = asyncio.Lock()
        self._closed = False
        self._started_at = time.monotonic()
        self._begun = False
        self._terminated = False
        self._terminating = False
        self._last_final_turn_order = -1
        self.accepting_turn = True
        self._turn_final = False
        self._sent_audio = False

    @property
    def reusable(self) -> bool:
        client = self._client
        socket = getattr(client, "_websocket", None)
        stopped = getattr(client, "_stop_event", None)
        return (
            self._connected
            and not self._closed
            and not self._terminated
            and self._error is None
            and not self._overflow
            and self._queue.empty()
            and (socket is None or getattr(socket, "close_code", None) is None)
            and (stopped is None or not stopped.is_set())
        )

    async def finish_turn(self) -> None:
        # ForceEndpoint flushes a local VAD boundary without TerminateSession.
        # Wait for its final Turn via transcripts(); never synthesize a final.
        if self._error is not None:
            raise self._error
        if not self._turn_final:
            if self._sent_audio:
                await self._client.force_endpoint()
            else:
                self._offer(None)

    def _offer(self, value: STTTranscriptChunk | ProviderError | None) -> None:
        if self._overflow:
            if value is None and not self._queue.full():
                self._queue.put_nowait(None)
            return
        if self._queue.full():
            while not self._queue.empty():
                self._queue.get_nowait()
            self._overflow = True
            value = ProviderError(
                code=ProviderErrorCode.PROVIDER,
                message="STT transcript buffer capacity exceeded",
                provider_key=_ASSEMBLYAI_PROVIDER_KEY,
                retryable=False,
            )
        self._queue.put_nowait(value)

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
            if self._closed:
                return
            turn_order = getattr(event, "turn_order", None)
            if not self.accepting_turn:
                if isinstance(turn_order, int) and getattr(event, "end_of_turn", False):
                    self._last_final_turn_order = max(self._last_final_turn_order, turn_order)
                return
            text = getattr(event, "transcript", "") or ""
            if not text:
                return
            if isinstance(turn_order, int) and turn_order <= self._last_final_turn_order:
                return  # Replayed/formatted versions of an already-final vendor turn.
            is_final = bool(getattr(event, "end_of_turn", False))
            if is_final:
                self._turn_final = True
                # Ignore every later callback until the next lease. This also
                # fences queued formatted finals without a vendor turn order.
                self.accepting_turn = False
                if isinstance(turn_order, int):
                    self._last_final_turn_order = turn_order
                _event("transcript_final_received", **self.context)
            self._offer(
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
            self._error = _normalize_assemblyai_error(
                event if isinstance(event, Exception) else Exception(str(message))
            )
            _event(
                "provider_error",
                failure_category=self._error.category,
                status=self._error.status,
                **self.context,
            )
            self._offer(self._error)

        async def on_begin(_client: Any, event: Any) -> None:
            # The vendor Begin acknowledgement, not connect() returning, counts as a session.
            if self._begun:
                return
            self._begun = True
            identifier = getattr(event, "id", None)
            if isinstance(identifier, str):
                self.context["provider_session_hash"] = sha256(identifier.encode()).hexdigest()[:16]
            _event(
                "session_established",
                duration_ms=int((time.monotonic() - self._started_at) * 1000),
                **self.context,
            )

        async def on_termination(_client: Any, event: Any) -> None:
            if self._terminated:
                return
            self._terminated = True
            self._connected = False
            if not self._terminating:
                self._error = ProviderError(
                    code=ProviderErrorCode.PROVIDER,
                    category="network",
                    message="Speech connection ended unexpectedly.",
                    provider_key=_ASSEMBLYAI_PROVIDER_KEY,
                    retryable=True,
                )
                self._offer(self._error)
            else:
                self._offer(None)
            _event("termination_acknowledged", **self.context)

        self._client.on(RealTimeEvents.Turn, on_turn)
        self._client.on(RealTimeEvents.Error, on_error)
        self._client.on(RealTimeEvents.Begin, on_begin)
        self._client.on(RealTimeEvents.Termination, on_termination)
        await self._client.connect(
            RealTimeParameters(
                speech_model=speech_model,
                sample_rate=sample_rate_hz,
                language_codes=[self.language] if self.language else None,
            )
        )
        if self._error is not None:
            raise self._error
        self._connected = True
        _event("transport_connected", **self.context)

    async def send(self, frame: STTAudioFrame) -> None:
        if self._client is None or not self._connected:
            raise ProviderError(
                code=ProviderErrorCode.PROVIDER,
                message="stt session not connected",
                provider_key=_ASSEMBLYAI_PROVIDER_KEY,
                retryable=False,
            )
        self._sent_audio = True
        await self._client.stream(frame.data)

    async def finish(self) -> None:
        async with self._disconnect_lock:
            if self._client is not None and self._connected:
                self._terminating = True
                _event("termination_requested", **self.context)
                await self._client.disconnect(terminate=True)
                self._connected = False
        if self._error is not None:
            raise self._error
        self._offer(None)

    async def transcripts(self) -> AsyncIterator[STTTranscriptChunk]:
        while True:
            chunk = await self._queue.get()
            if chunk is None:
                return
            if isinstance(chunk, ProviderError):
                raise chunk
            yield chunk

    async def close(self) -> None:
        async with self._disconnect_lock:
            if self._closed:
                return
            client = self._client
            _event("closure_attempt", **self.context)
            if client is not None:
                await client.disconnect(terminate=False)
                # SDK 1.5.4 swallows websocket close errors. Check its pinned transport
                # handle before calling local closure confirmed; retain on uncertainty.
                if not hasattr(client, "_websocket"):
                    _event("closure_unknown", **self.context)
                    raise RuntimeError("STT SDK transport closure cannot be verified")
                socket = client._websocket
                if socket is not None and getattr(socket, "close_code", None) is None:
                    _event("closure_unknown", **self.context)
                    raise RuntimeError("STT transport closure not confirmed")
            self._connected = False
            self._closed = True
            self._client = None
            _event(
                "local_closure_confirmed",
                duration_ms=int((time.monotonic() - self._started_at) * 1000),
                **self.context,
            )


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
        raise ProviderError(
            code=ProviderErrorCode.INVALID_REQUEST,
            category="invalid_configuration",
            message="Speech model is unsupported",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
        ) from None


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
    status = getattr(exc, "status_code", getattr(exc, "code", None))
    status = status if isinstance(status, int) and 100 <= status <= 599 else None
    if "too many concurrent" in message:
        category, text = "concurrent_capacity", "Speech provider concurrent capacity reached."
    elif "sessions per minute" in message or "session start" in message:
        category, text = "session_start_rate", "Speech session start limit reached; wait."
    elif status == 429 or "429" in message or "rate limit" in message:
        category, text = "rate_limit", "Speech provider rate limit reached; wait before retrying."
    else:
        category, text = "", ""
    if category:
        return ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            category=category,
            status=status,
            message=text,
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    if (
        status in {401, 403}
        or "401" in message
        or "authentication" in message
        or ("unauthorized" in message and "1008" not in message)
    ):
        return ProviderError(
            code=ProviderErrorCode.AUTH,
            message="authentication failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=False,
        )
    if isinstance(exc, TimeoutError) or "timeout" in message:
        return ProviderError(
            code=ProviderErrorCode.TIMEOUT,
            message="connection failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    if status == 400 or "invalid parameter" in message or "invalid model" in message:
        return ProviderError(
            code=ProviderErrorCode.INVALID_REQUEST,
            category="invalid_configuration",
            message="Speech provider configuration rejected",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
        )
    if status in {502, 503} or "overloaded" in message:
        return ProviderError(
            code=ProviderErrorCode.PROVIDER,
            category="overload",
            status=status,
            message="Speech provider is temporarily unavailable",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    if isinstance(exc, OSError):
        return ProviderError(
            code=ProviderErrorCode.PROVIDER,
            category="network",
            message="Speech connection failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    if status is not None and status >= 500:
        return ProviderError(
            code=ProviderErrorCode.PROVIDER,
            category="provider_failure",
            status=status,
            message="Speech provider failed",
            provider_key=_ASSEMBLYAI_PROVIDER_KEY,
            retryable=True,
        )
    return ProviderError(
        code=ProviderErrorCode.UNKNOWN,
        message="Speech recognition provider failed",
        provider_key=_ASSEMBLYAI_PROVIDER_KEY,
        retryable=False,
    )
