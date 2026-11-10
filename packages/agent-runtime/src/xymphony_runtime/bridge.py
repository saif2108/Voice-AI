"""Bridge between MediaTransport and AgentRuntime (Phase 2 Step 6)."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from contextlib import aclosing
from time import monotonic
from typing import cast
from uuid import UUID

from xymphony_contracts import Event
from xymphony_contracts.enums import EventType
from xymphony_contracts.events import ErrorPayload, TranscriptFramePayload, TTSChunkPayload
from xymphony_contracts.media_transport import (
    MediaTransport,
    MediaTransportConfig,
    TransportAudioFrame,
    TransportAudioInputEvent,
    TransportAudioInputKind,
    TransportAudioOutputFrame,
    TransportConnectionState,
    TransportErrorEvent,
    TransportParticipantEvent,
)
from xymphony_contracts.tts import TTSOutputAudioResolver
from xymphony_runtime.errors import RuntimeNotRunningError
from xymphony_runtime.input import RuntimeInput
from xymphony_runtime.lifecycle import RuntimeSessionLifecycleState
from xymphony_runtime.observations import RuntimeObservation, lifecycle_transition
from xymphony_runtime.runtime import AgentRuntime

logger = logging.getLogger(__name__)

RuntimeEventHandler = Callable[[Event], None]

_ASSISTANT_OUTPUT_EVENT_TYPES = frozenset(
    {
        EventType.LLM_TOKEN,
        EventType.LLM_RESPONSE,
        EventType.TTS_CHUNK,
    }
)


class RuntimeMediaBridge:
    """Transport-agnostic adapter connecting MediaTransport to AgentRuntime."""

    def __init__(
        self,
        *,
        runtime: AgentRuntime,
        transport: MediaTransport,
        tts_output_resolver: TTSOutputAudioResolver | None = None,
    ) -> None:
        self._runtime = runtime
        self._transport = transport
        self._tts_output_resolver = tts_output_resolver
        self._shutdown = asyncio.Event()
        self._lifecycle_state = RuntimeSessionLifecycleState.INITIALIZING
        self._observations: deque[RuntimeObservation] = deque(maxlen=512)
        self._runtime_events: deque[Event] = deque(maxlen=512)
        self._runtime_event_handlers: list[RuntimeEventHandler] = []
        self._background_tasks: set[asyncio.Task[None]] = set()
        self._tts_output_lock = asyncio.Lock()
        self._pending_tts_output: asyncio.Task[None] | None = None
        self._output_turn_id: UUID | None = None
        self._playback_observation_turn_id: UUID | None = None
        self._utterance_id: str | None = None
        self._recent_utterances: deque[str] = deque(maxlen=64)
        self._stt_retry_at = 0.0
        self._runtime_listener_registered = False
        self._transport_handlers_registered = False
        self._output_chunk_indexes: dict[str, int] = {}
        self._announced_tts_turns: set[str] = set()
        self._transport_config: MediaTransportConfig | None = None
        self.connection_states: deque[TransportConnectionState] = deque(maxlen=128)
        self.participant_events: deque[TransportParticipantEvent] = deque(maxlen=128)
        self.errors: deque[TransportErrorEvent] = deque(maxlen=128)

    @property
    def runtime(self) -> AgentRuntime:
        return self._runtime

    @property
    def transport(self) -> MediaTransport:
        return self._transport

    @property
    def lifecycle_state(self) -> RuntimeSessionLifecycleState:
        return self._lifecycle_state

    @property
    def observations(self) -> tuple[RuntimeObservation, ...]:
        return tuple(self._observations)

    @property
    def runtime_events(self) -> tuple[Event, ...]:
        return tuple(self._runtime_events)

    @property
    def assistant_output_events(self) -> tuple[Event, ...]:
        return tuple(
            event for event in self._runtime_events if event.type in _ASSISTANT_OUTPUT_EVENT_TYPES
        )

    @property
    def published_output_frames(self) -> tuple[TransportAudioOutputFrame, ...]:
        publish = getattr(self._transport, "published_output_frames", None)
        if isinstance(publish, list):
            return tuple(publish)
        return ()

    def on_runtime_event(self, handler: RuntimeEventHandler) -> None:
        self._runtime_event_handlers.append(handler)

    async def run(self, config: MediaTransportConfig) -> None:
        wait_tasks: list[asyncio.Task[None]] = []
        self._transition(RuntimeSessionLifecycleState.INITIALIZING)
        self._register_transport_handlers()
        self._register_runtime_listener()

        logger.info(
            "bridge_starting",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "room": config.room_name,
            },
        )
        try:
            await self._runtime.start()
            self._transition(RuntimeSessionLifecycleState.CONNECTING)
            self._transport_config = config
            await self._transport.connect(config)
            self._transition(RuntimeSessionLifecycleState.CONNECTED)

            disconnect_task = self._track_task(
                asyncio.create_task(
                    self._transport.wait_until_disconnected(),
                    name=f"bridge-{self._runtime.context.session_id}-wait-disconnect",
                )
            )
            shutdown_task = self._track_task(
                asyncio.create_task(
                    self._wait_for_shutdown(),
                    name=f"bridge-{self._runtime.context.session_id}-wait-shutdown",
                )
            )
            wait_tasks = [disconnect_task, shutdown_task]

            done, pending = await asyncio.wait(wait_tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            await self._cancel_tasks(pending)
        except asyncio.CancelledError:
            self._transition(RuntimeSessionLifecycleState.STOPPING)
            raise
        except Exception as exc:
            await self._handle_connect_failure(str(exc))
            logger.exception(
                "bridge_connect_failed",
                extra={"session_id": str(self._runtime.context.session_id)},
            )
            raise RuntimeError("voice_transport_start_failed") from None
        else:
            if self._shutdown.is_set():
                self._transition(RuntimeSessionLifecycleState.STOPPING)
        finally:
            await self._teardown(wait_tasks)

    async def shutdown(self) -> None:
        self._shutdown.set()

    async def announce(self, text: str) -> None:
        """Ordered, real TTS output; no synthetic customer transcript or claim update."""
        async with self._tts_output_lock:
            try:
                async with asyncio.timeout(30):
                    index = 0
                    async with aclosing(self._runtime.announcement_audio(text)) as stream:
                        async for audio in stream:
                            if self._shutdown.is_set():
                                clear = getattr(self._transport, "clear_audio_output", None)
                                if callable(clear):
                                    clear()
                                return
                            await self._transport.publish_audio_output(
                                TransportAudioOutputFrame(
                                    room_name=self._transport_config.room_name
                                    if self._transport_config
                                    else "",
                                    data=audio.data,
                                    sample_rate_hz=audio.sample_rate_hz,
                                    channels=audio.channels,
                                    duration_ms=audio.duration_ms,
                                    chunk_index=index,
                                    turn_id="announcement",
                                )
                            )
                            index += 1
                    playout = getattr(self._transport, "wait_for_audio_playout", None)
                    if callable(playout):
                        await playout()
            except BaseException:
                clear = getattr(self._transport, "clear_audio_output", None)
                if callable(clear):
                    clear()
                raise

    async def handle_input(self, runtime_input: RuntimeInput) -> None:
        if not self._runtime.running:
            raise RuntimeNotRunningError("runtime is not running")
        await self._runtime.handle_input(runtime_input)

    def _register_transport_handlers(self) -> None:
        if self._transport_handlers_registered:
            return
        self._transport_handlers_registered = True
        self._transport.on_connection_state(self._on_connection_state)
        self._transport.on_participant_event(self._on_participant_event)
        self._transport.on_error(self._on_transport_error)
        self._transport.on_audio_input(self._on_transport_audio_input)
        self._transport.on_audio_frame(self._on_transport_audio_frame)
        set_active_turn_check = getattr(self._transport, "set_active_turn_check", None)
        if callable(set_active_turn_check):
            set_active_turn_check(self._has_active_turn)

    def _has_active_turn(self) -> bool:
        turn = self._runtime.current_turn
        return turn is not None and not turn.state.is_terminal

    def _register_runtime_listener(self) -> None:
        if self._runtime_listener_registered:
            return
        self._runtime_listener_registered = True

        def _listener(event: Event) -> None:
            if event.type in {EventType.USER_SPEECH_STARTED, EventType.AGENT_INTERRUPTED}:
                self._playback_observation_turn_id = None
            elif event.turn_id is not None and event.turn_id != self._playback_observation_turn_id:
                self._playback_observation_turn_id = None
            if (
                event.type == EventType.ERROR
                and isinstance(event.payload, ErrorPayload)
                and event.payload.code == "voice_session_stopped"
            ):
                self._shutdown.set()
            if (
                event.type == EventType.ERROR
                and isinstance(event.payload, ErrorPayload)
                and event.payload.stage == "stt"
                and event.payload.failure_category == "session_start_rate"
                and event.payload.retry_after_seconds is not None
            ):
                self._stt_retry_at = monotonic() + event.payload.retry_after_seconds
            self._runtime_events.append(event)
            for handler in self._runtime_event_handlers:
                handler(event)
            if event.type == EventType.AGENT_INTERRUPTED or (
                event.type == EventType.ERROR and event.turn_id == self._output_turn_id
            ):
                if self._pending_tts_output is not None:
                    self._pending_tts_output.cancel()
                clear = getattr(self._transport, "clear_audio_output", None)
                if callable(clear):
                    clear()
                self._output_turn_id = None
            if event.type == EventType.TTS_CHUNK:
                self._pending_tts_output = self._track_task(
                    asyncio.create_task(self._publish_tts_output(event))
                )
            self._publish_client_event(event)

        self._runtime.on_event(_listener)
        self._runtime.set_tts_output_waiter(self._wait_for_tts_output)
        playout = getattr(self._transport, "wait_for_audio_playout", None)
        if callable(playout):

            async def wait_for_playout() -> None:
                turn_id = self._runtime.current_turn_id
                task = asyncio.create_task(playout())
                try:
                    while not task.done():
                        await asyncio.wait({task}, timeout=0.1)
                        await self._runtime.assert_audio_owner()
                    await task
                    await self._runtime.assert_audio_owner()
                except BaseException:
                    clear = getattr(self._transport, "clear_audio_output", None)
                    if callable(clear):
                        clear()
                    raise
                finally:
                    if not task.done():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                publish = getattr(self._transport, "publish_runtime_event", None)
                if turn_id is not None and not self._runtime.context.is_turn_cancelled(turn_id):
                    self._output_turn_id = None
                    if callable(publish):
                        try:
                            scope = {
                                "output_generation": str(turn_id),
                                "connection_id": self._transport_config.room_name
                                if self._transport_config
                                else "",
                                "session_id": str(self._runtime.context.session_id),
                                "turn_id": str(turn_id),
                                "assignment_generation": str(
                                    self._runtime.context.assignment_generation or 0
                                ),
                            }
                            await publish({"type": "WorkerAudioQueueDrained", **scope})
                            self._playback_observation_turn_id = turn_id
                            request = getattr(self._transport, "request_browser_playback_ack", None)
                            if callable(request):
                                self._track_task(
                                    asyncio.create_task(
                                        self._observe_browser_playback(turn_id, scope)
                                    )
                                )
                        except Exception:
                            # Notification delivery cannot undo completed local
                            # playout or turn it into an uncertain provider failure.
                            logger.warning("bridge_playout_notice_failed")

            self._runtime.set_playout_waiter(wait_for_playout)

    async def _observe_browser_playback(self, turn_id: UUID, scope: dict[str, str]) -> None:
        """Collect optional browser evidence without upgrading delivery receipts."""
        request = getattr(self._transport, "request_browser_playback_ack", None)
        publish = getattr(self._transport, "publish_runtime_event", None)
        if not callable(request) or not callable(publish):
            return
        task = None
        try:
            await self._runtime.assert_audio_owner()
            if (
                self._shutdown.is_set()
                or self._playback_observation_turn_id != turn_id
                or self._runtime.current_turn_id not in (None, turn_id)
                or scope["assignment_generation"]
                != str(self._runtime.context.assignment_generation or 0)
                or self._runtime.context.is_turn_cancelled(turn_id)
            ):
                return
            task = asyncio.create_task(request(scope))
            while not task.done():
                await asyncio.wait({task}, timeout=0.1)
                await self._runtime.assert_audio_owner()
                if (
                    self._shutdown.is_set()
                    or self._playback_observation_turn_id != turn_id
                    or self._runtime.current_turn_id not in (None, turn_id)
                    or scope["assignment_generation"]
                    != str(self._runtime.context.assignment_generation or 0)
                    or self._runtime.context.is_turn_cancelled(turn_id)
                ):
                    return
            result = await task
            await self._runtime.assert_audio_owner()
            if (
                result is not None
                and not self._shutdown.is_set()
                and self._playback_observation_turn_id == turn_id
                and self._runtime.current_turn_id in (None, turn_id)
                and scope["assignment_generation"]
                == str(self._runtime.context.assignment_generation or 0)
                and not self._runtime.context.is_turn_cancelled(turn_id)
            ):
                await publish(
                    {
                        **scope,
                        "type": "BrowserPlaybackAcknowledged"
                        if result
                        else "BrowserPlaybackUnconfirmed",
                        "observation": "audio_element_playing" if result else "unconfirmed",
                    }
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("bridge_browser_playback_observation_failed")
        finally:
            if task is not None:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _wait_for_tts_output(self) -> None:
        if self._pending_tts_output is not None:
            await self._pending_tts_output

    def _publish_client_event(self, event: Event) -> None:
        publish = getattr(self._transport, "publish_runtime_event", None)
        if not callable(publish):
            return
        if event.type not in {
            EventType.USER_SPEECH_STARTED,
            EventType.USER_SPEECH_ENDED,
            EventType.TRANSCRIPT_FRAME,
            EventType.LLM_RESPONSE,
            EventType.TTS_CHUNK,
            EventType.ERROR,
        }:
            return
        if event.type == EventType.TRANSCRIPT_FRAME and (
            not isinstance(event.payload, TranscriptFramePayload) or not event.payload.is_final
        ):
            return
        turn_id = str(event.turn_id) if event.turn_id else ""
        if event.type == EventType.TTS_CHUNK:
            if turn_id in self._announced_tts_turns:
                return
            self._announced_tts_turns.add(turn_id)
            if len(self._announced_tts_turns) > 64:
                self._announced_tts_turns = {turn_id}
                self._output_chunk_indexes = {turn_id: self._output_chunk_indexes.get(turn_id, 0)}
        payload: dict[str, str | bool | float | None] = {
            "type": event.type.value,
            "session_id": str(event.session_id),
            "turn_id": turn_id,
            "sequence": str(event.sequence),
            "assignment_generation": str(self._runtime.context.assignment_generation or 0),
        }
        if isinstance(event.payload, TranscriptFramePayload):
            payload["text"] = event.payload.text
        elif isinstance(event.payload, ErrorPayload):
            payload["code"] = event.payload.code
            payload["retryable"] = event.payload.retryable
            payload["stage"] = event.payload.stage or "runtime"
            payload["failure_category"] = event.payload.failure_category or event.payload.code
            payload["retry_after_seconds"] = event.payload.retry_after_seconds
            if event.payload.provider_key:
                payload["provider_key"] = event.payload.provider_key
            payload["trace_id"] = self._runtime.context.trace_id
            payload["output_generation"] = turn_id
            if self._transport_config is not None:
                payload["connection_id"] = self._transport_config.room_name
        try:
            result = publish(payload)
            if asyncio.iscoroutine(result):
                # The task owns the actual coroutine even if teardown cancels
                # it before it starts; a wrapper would leave it unawaited.
                task = self._track_task(asyncio.create_task(result))

                def completed(send_task: asyncio.Task[None]) -> None:
                    if not send_task.cancelled() and send_task.exception() is not None:
                        exception = send_task.exception()
                        assert exception is not None
                        logger.warning(
                            "bridge_client_event_publish_failed",
                            extra={
                                "session_id": str(event.session_id),
                                "event_type": event.type.value,
                            },
                            exc_info=(type(exception), exception, exception.__traceback__),
                        )

                task.add_done_callback(completed)
        except Exception:
            logger.warning(
                "bridge_client_event_publish_failed",
                extra={"session_id": str(event.session_id), "event_type": event.type.value},
                exc_info=True,
            )

    async def _publish_tts_output(self, event: Event) -> None:
        # Runtime TTS events arrive in order, but each event is dispatched as a
        # separate task. Serialize transport writes so audio frames cannot be
        # reordered while the media source awaits its internal queue.
        async with self._tts_output_lock:
            await self._publish_tts_output_serial(event)

    async def _publish_tts_output_serial(self, event: Event) -> None:
        if not self._voice_output_enabled():
            return
        if event.turn_id is None:
            return
        if self._runtime.context.is_turn_cancelled(event.turn_id):
            return
        if event.turn_id != self._runtime.current_turn_id:
            return
        if (
            self._lifecycle_state
            in {
                RuntimeSessionLifecycleState.STOPPING,
                RuntimeSessionLifecycleState.STOPPED,
                RuntimeSessionLifecycleState.FAILED,
            }
            or self._transport.connection_state != TransportConnectionState.CONNECTED
        ):
            return
        payload = event.payload
        if not isinstance(payload, TTSChunkPayload):
            return
        resolver = self._resolve_tts_output_audio()
        if resolver is None:
            return
        audio = resolver.resolve_output_audio(payload.audio_ref)
        if audio is None:
            if payload.is_final:
                return  # Providers may finish with a metadata-only marker.
            raise RuntimeError("tts_audio_unavailable")
        turn_key = str(event.turn_id)
        chunk_index = self._output_chunk_indexes.get(turn_key, 0)
        self._output_chunk_indexes[turn_key] = chunk_index + 1
        room_name = self._transport_config.room_name if self._transport_config else ""
        output_frame = TransportAudioOutputFrame(
            room_name=room_name,
            data=audio.data,
            sample_rate_hz=audio.sample_rate_hz,
            channels=audio.channels,
            duration_ms=audio.duration_ms,
            chunk_index=chunk_index,
            turn_id=turn_key,
        )
        logger.debug(
            "bridge_tts_output_published",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "turn_id": turn_key,
                "chunk_index": chunk_index,
                "duration_ms": audio.duration_ms,
            },
        )
        await self._runtime.assert_audio_owner()
        if self._runtime.context.is_turn_cancelled(event.turn_id):
            return
        try:
            self._runtime.mark_audio_submission(event.turn_id)
            await self._transport.publish_audio_output(output_frame)
            self._output_turn_id = event.turn_id
            self._runtime.mark_audio_queued(event.turn_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "bridge_tts_output_publish_failed",
                extra={
                    "session_id": str(self._runtime.context.session_id),
                    "turn_id": turn_key,
                    "chunk_index": chunk_index,
                },
                exc_info=True,
            )
            raise RuntimeError("Voice audio could not be published") from None

    def _resolve_tts_output_audio(self) -> TTSOutputAudioResolver | None:
        if self._tts_output_resolver is not None:
            return self._tts_output_resolver
        provider = getattr(self._runtime, "_tts_provider", None)
        if provider is not None and hasattr(provider, "resolve_output_audio"):
            return cast(TTSOutputAudioResolver, provider)
        return None

    def _voice_output_enabled(self) -> bool:
        return (
            self._runtime.running
            and not self._shutdown.is_set()
            and not self._runtime.context.shutdown_requested
            and self._runtime.voice_output_enabled
            and self._resolve_tts_output_audio() is not None
        )

    async def _wait_for_shutdown(self) -> None:
        await self._shutdown.wait()

    async def _on_connection_state(self, state: TransportConnectionState) -> None:
        self.connection_states.append(state)
        logger.info(
            "bridge_transport_state",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "state": state.value,
            },
        )

    async def _on_participant_event(self, event: TransportParticipantEvent) -> None:
        self.participant_events.append(event)
        self._observations.append(event)
        logger.info(
            "bridge_participant_event",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "kind": event.kind.value,
                "identity": event.identity,
            },
        )

    async def _on_transport_audio_input(self, event: TransportAudioInputEvent) -> None:
        if not self._voice_input_enabled():
            return
        if event.kind == TransportAudioInputKind.STARTED:
            if monotonic() < self._stt_retry_at:
                return
            if event.utterance_id is not None:
                if event.utterance_id in self._recent_utterances:
                    return  # Duplicate/late onset must not cancel a newer turn.
                self._recent_utterances.append(event.utterance_id)
            current_turn = self._runtime.current_turn
            if current_turn is not None and not current_turn.state.is_terminal:
                logger.info(
                    "bridge_barge_in",
                    extra={
                        "session_id": str(self._runtime.context.session_id),
                        "participant": event.participant_identity,
                        "turn_id": str(current_turn.id),
                    },
                )
                await self._runtime.handle_input(RuntimeInput.cancel_turn(current_turn.id))
            logger.info(
                "bridge_user_speech_started",
                extra={
                    "session_id": str(self._runtime.context.session_id),
                    "participant": event.participant_identity,
                },
            )
            await self._runtime.handle_input(RuntimeInput.user_speech_started())
            self._utterance_id = event.utterance_id
            return

        if event.utterance_id is not None and event.utterance_id != self._utterance_id:
            return
        turn = self._runtime.current_turn
        if turn is None or turn.state.is_terminal:
            logger.info(
                "bridge_audio_input_ended_ignored",
                extra={
                    "session_id": str(self._runtime.context.session_id),
                    "participant": event.participant_identity,
                },
            )
            return
        logger.info(
            "bridge_user_speech_ended",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "participant": event.participant_identity,
            },
        )
        await self._runtime.handle_input(RuntimeInput.user_speech_ended())

    async def _on_transport_audio_frame(self, frame: TransportAudioFrame) -> None:
        if not self._voice_input_enabled():
            return
        turn = self._runtime.current_turn
        if turn is None or turn.state.is_terminal:
            # A media track may remain open during silence or after STT has finalized
            # a turn. Only a transport speech-start boundary may begin another turn.
            return

        logger.debug(
            "bridge_audio_frame_received",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "participant": frame.participant_identity,
                "duration_ms": frame.duration_ms,
                "sample_rate_hz": frame.sample_rate_hz,
            },
        )
        await self._runtime.handle_input(
            RuntimeInput.audio_frame(
                frame.data,
                duration_ms=frame.duration_ms,
                sample_rate_hz=frame.sample_rate_hz,
                channels=frame.channels,
            )
        )

    def _voice_input_enabled(self) -> bool:
        return (
            self._runtime.running
            and not self._shutdown.is_set()
            and not self._runtime.context.shutdown_requested
            and self._runtime.speech_input_enabled
        )

    async def _on_transport_error(self, event: TransportErrorEvent) -> None:
        if self._shutdown.is_set():
            return
        self._record_transport_error(event)
        if self._runtime.running:
            await self._runtime.handle_input(
                RuntimeInput.error(code=event.code, message=event.message)
            )
        if self._lifecycle_state not in {
            RuntimeSessionLifecycleState.STOPPING,
            RuntimeSessionLifecycleState.STOPPED,
        }:
            self._transition(RuntimeSessionLifecycleState.FAILED)

    async def _handle_connect_failure(self, message: str) -> None:
        if self._lifecycle_state == RuntimeSessionLifecycleState.FAILED:
            return
        event = TransportErrorEvent(
            code="session_connect_failed",
            message=message,
            retryable=False,
        )
        self._record_transport_error(event)
        if self._runtime.running:
            await self._runtime.handle_input(
                RuntimeInput.error(code=event.code, message=event.message)
            )
        self._transition(RuntimeSessionLifecycleState.FAILED)

    def _record_transport_error(self, event: TransportErrorEvent) -> None:
        self.errors.append(event)
        self._observations.append(event)
        logger.error(
            "bridge_transport_error",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "code": event.code,
                "error_message": event.message,
            },
        )

    async def _teardown(self, wait_tasks: list[asyncio.Task[None]]) -> None:
        await self._cancel_tasks(wait_tasks)
        if self._background_tasks:
            await self._cancel_tasks(set(self._background_tasks))
        if self._lifecycle_state not in {
            RuntimeSessionLifecycleState.FAILED,
            RuntimeSessionLifecycleState.STOPPING,
        }:
            self._transition(RuntimeSessionLifecycleState.STOPPING)
        try:
            if self._runtime.running:
                await self._runtime.stop(reason="connection_detached")
        finally:
            try:
                if self._transport.connection_state != TransportConnectionState.DISCONNECTED:
                    await self._transport.disconnect()
            finally:
                if self._background_tasks:
                    await self._cancel_tasks(set(self._background_tasks))
                if self._lifecycle_state != RuntimeSessionLifecycleState.FAILED:
                    self._transition(RuntimeSessionLifecycleState.STOPPED)
                logger.info(
                    "bridge_ended",
                    extra={
                        "session_id": str(self._runtime.context.session_id),
                        "lifecycle_state": self._lifecycle_state.value,
                    },
                )

    def _transition(self, state: RuntimeSessionLifecycleState) -> None:
        self._lifecycle_state = state
        transition = lifecycle_transition(state)
        self._observations.append(transition)
        logger.info(
            "bridge_lifecycle_state",
            extra={
                "session_id": str(self._runtime.context.session_id),
                "state": state.value,
            },
        )

    def _track_task(self, task: asyncio.Task[None]) -> asyncio.Task[None]:
        if len(self._background_tasks) >= 128:
            task.cancel()
            raise RuntimeError("voice output capacity exhausted")
        self._background_tasks.add(task)

        def _done(completed: asyncio.Task[None]) -> None:
            self._background_tasks.discard(completed)

        task.add_done_callback(_done)
        return task

    async def _cancel_tasks(
        self,
        tasks: set[asyncio.Task[None]] | list[asyncio.Task[None]],
    ) -> None:
        for task in tasks:
            if task.done():
                continue
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
