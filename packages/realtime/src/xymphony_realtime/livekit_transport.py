"""LiveKit rtc.Room adapter implementing MediaTransport. Not LiveKit Agents."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import Awaitable, Callable
from typing import cast
from uuid import uuid4

from livekit import rtc

from xymphony_contracts.media_transport import (
    AudioFrameHandler,
    AudioInputHandler,
    ConnectionStateHandler,
    MediaTransportConfig,
    ParticipantEventHandler,
    TransportAudioFrame,
    TransportAudioInputEvent,
    TransportAudioInputKind,
    TransportAudioOutputFrame,
    TransportConnectionState,
    TransportErrorEvent,
    TransportErrorHandler,
    TransportParticipantEvent,
    TransportParticipantEventKind,
)
from xymphony_realtime.activity_detector import AudioActivityDetector

logger = logging.getLogger(__name__)
_CONNECT_TIMEOUT_SECONDS = 30.0


class LiveKitMediaTransport:
    """MediaTransport backed by livekit.rtc.Room."""

    def __init__(self) -> None:
        self._room = rtc.Room()
        self._state = TransportConnectionState.DISCONNECTED
        self._config: MediaTransportConfig | None = None
        self._participant_handlers: list[ParticipantEventHandler] = []
        self._state_handlers: list[ConnectionStateHandler] = []
        self._error_handlers: list[TransportErrorHandler] = []
        self._audio_frame_handlers: list[AudioFrameHandler] = []
        self._audio_input_handlers: list[AudioInputHandler] = []
        self._has_active_turn: Callable[[], bool] = lambda: False
        self._disconnect_event = asyncio.Event()
        self._handlers_registered = False
        self._audio_tasks: dict[str, asyncio.Task[None]] = {}
        self._speech_tasks: set[asyncio.Task[None]] = set()
        self._audio_stopping = False
        self._audio_source: rtc.AudioSource | None = None
        self._output_turn_id: str | None = None
        self._output_epoch = 0
        self._local_audio_track: rtc.LocalAudioTrack | None = None
        self._output_sample_rate_hz = 16_000
        self._output_channels = 1
        self._expected_sip: tuple[str, str] | None = None
        self._expected_browser: str | None = None
        self._playback_ack: tuple[dict[str, str], asyncio.Future[bool], int] | None = None
        self._ready_handler: Callable[[], Awaitable[None]] | None = None

    def require_sip_participant(self, identity: str, attempt_id: str) -> None:
        if self._state != TransportConnectionState.DISCONNECTED:
            raise RuntimeError("Configure participant binding before connecting")
        self._expected_sip = (identity, attempt_id)

    def on_media_ready(self, handler: Callable[[], Awaitable[None]]) -> None:
        self._ready_handler = handler

    def require_browser_participant(self, identity: str) -> None:
        if self._state != TransportConnectionState.DISCONNECTED:
            raise RuntimeError("Configure participant binding before connecting")
        self._expected_browser = identity

    def accepts_participant(self, participant: rtc.RemoteParticipant) -> bool:
        if self._expected_sip is None:
            return self._expected_browser is None or participant.identity == self._expected_browser
        identity, attempt_id = self._expected_sip
        return bool(
            participant.identity == identity
            and participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
            and participant.attributes.get("xymphony.call_attempt") == attempt_id
            and participant.attributes.get("sip.callID")
            and participant.attributes.get("sip.callStatus") == "active"
        )

    @property
    def connection_state(self) -> TransportConnectionState:
        return self._state

    @property
    def room(self) -> rtc.Room:
        return self._room

    def on_participant_event(self, handler: ParticipantEventHandler) -> None:
        self._participant_handlers.append(handler)

    def on_connection_state(self, handler: ConnectionStateHandler) -> None:
        self._state_handlers.append(handler)

    def on_error(self, handler: TransportErrorHandler) -> None:
        self._error_handlers.append(handler)

    def on_audio_frame(self, handler: AudioFrameHandler) -> None:
        self._audio_frame_handlers.append(handler)

    def set_active_turn_check(self, check: Callable[[], bool]) -> None:
        """Let microphone onset detection account for in-flight assistant work."""
        self._has_active_turn = check

    def on_audio_input(self, handler: AudioInputHandler) -> None:
        self._audio_input_handlers.append(handler)

    async def connect(self, config: MediaTransportConfig) -> None:
        self._config = config
        self._register_room_handlers()
        await self._set_state(TransportConnectionState.CONNECTING)
        try:
            await asyncio.wait_for(
                self._room.connect(config.url, config.token), timeout=_CONNECT_TIMEOUT_SECONDS
            )
        except Exception as exc:
            message = (
                "LiveKit connection timed out"
                if isinstance(exc, TimeoutError)
                else "LiveKit connection failed"
            )
            await self._emit_error("connect_failed", message, retryable=True)
            await self._set_state(TransportConnectionState.FAILED)
            raise
        await self._set_state(TransportConnectionState.CONNECTED)
        # The SDK populates initial participants without participant_connected
        # events. Notify lifecycle consumers so an occupied room is not idle.
        for participant in tuple(self._room.remote_participants.values()):
            await self._emit_participant(
                TransportParticipantEvent(
                    kind=TransportParticipantEventKind.CONNECTED,
                    identity=participant.identity,
                    room_name=config.room_name,
                )
            )
        await self._setup_outgoing_audio(config)
        if self._ready_handler:
            await self._ready_handler()
        logger.info(
            "livekit_connected",
            extra={"room": config.room_name, "identity": config.participant_identity},
        )

    async def disconnect(self) -> None:
        if self._state == TransportConnectionState.DISCONNECTED:
            return
        await self._cancel_audio_tasks()
        await self._teardown_outgoing_audio()
        try:
            await asyncio.wait_for(self._room.disconnect(), timeout=10)
        finally:
            await self._set_state(TransportConnectionState.DISCONNECTED)
            self._disconnect_event.set()
            logger.info("livekit_disconnected")

    async def wait_until_disconnected(self) -> None:
        await self._disconnect_event.wait()

    async def publish_audio_output(self, frame: TransportAudioOutputFrame) -> None:
        if self._audio_source is None or self._state != TransportConnectionState.CONNECTED:
            raise ConnectionError("voice_output_disconnected")
        bytes_per_sample = 2 * frame.channels
        if (
            bytes_per_sample <= 0
            or len(frame.data) < bytes_per_sample
            or len(frame.data) % bytes_per_sample
        ):
            raise ValueError("Invalid PCM output frame")
        if (
            frame.sample_rate_hz != self._output_sample_rate_hz
            or frame.channels != self._output_channels
        ):
            raise ValueError("Unsupported speech audio format")
        samples_per_channel = len(frame.data) // bytes_per_sample
        lk_frame = rtc.AudioFrame(
            data=frame.data,
            sample_rate=frame.sample_rate_hz,
            num_channels=frame.channels,
            samples_per_channel=samples_per_channel,
        )
        previous_turn = self._output_turn_id
        if previous_turn != frame.turn_id:
            self._invalidate_playback_ack()
            self._output_epoch += 1
        epoch = self._output_epoch
        self._output_turn_id = frame.turn_id
        try:
            source = self._audio_source
            if source is None or self._state != TransportConnectionState.CONNECTED:
                raise ConnectionError("voice_output_disconnected")
            await source.capture_frame(lk_frame)
            logger.debug(
                "livekit_audio_output_published",
                extra={
                    "room": frame.room_name,
                    "chunk_index": frame.chunk_index,
                    "duration_ms": frame.duration_ms,
                },
            )
        except Exception as exc:
            if self._output_epoch == epoch:
                self._output_turn_id = previous_turn
            if self._state != TransportConnectionState.CONNECTED or "InvalidState" in str(exc):
                logger.debug(
                    "livekit_audio_output_capture_ignored_during_disconnect",
                    extra={"error": str(exc)},
                )
                raise ConnectionError("voice_output_disconnected") from None
            raise

    def clear_audio_output(self) -> None:
        """Drop queued assistant audio immediately on a real user interruption."""
        self._invalidate_playback_ack()
        self._output_epoch += 1
        self._output_turn_id = None
        if self._audio_source is not None:
            self._audio_source.clear_queue()

    async def publish_runtime_event(self, payload: dict[str, str | bool]) -> None:
        """Send a small, session-scoped status event to browser participants."""
        if self._state != TransportConnectionState.CONNECTED:
            return
        await self._room.local_participant.publish_data(
            json.dumps(payload), reliable=True, topic="xymphony.runtime"
        )

    def _invalidate_playback_ack(self) -> None:
        pending = self._playback_ack
        self._playback_ack = None
        if pending is not None and not pending[1].done():
            pending[1].set_result(False)

    async def request_browser_playback_ack(
        self, scope: dict[str, str], *, timeout_seconds: float = 5.0
    ) -> bool | None:
        """Bounded browser observation; never evidence of acoustic audibility.

        None means no explicitly bound browser. False means no valid report.
        This evidence is separate from local queue drainage and turn receipts.
        """
        if self._expected_browser is None or self._expected_sip is not None:
            return None
        if self._state != TransportConnectionState.CONNECTED or self._config is None:
            return False
        if scope.get("connection_id") != self._config.room_name:
            return False
        self._invalidate_playback_ack()
        expected = {
            **scope,
            "participant_identity": self._expected_browser,
            "ack_id": secrets.token_urlsafe(32),
            "observation": "audio_element_playing",
        }
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        pending = (expected, future, self._output_epoch)
        self._playback_ack = pending
        try:
            async with asyncio.timeout(timeout_seconds):
                await self._room.local_participant.publish_data(
                    json.dumps({**expected, "type": "BrowserPlaybackAcknowledgementRequested"}),
                    reliable=True,
                    topic="xymphony.runtime",
                    destination_identities=[self._expected_browser],
                )
                reported = await future
                return bool(
                    reported
                    and self._playback_ack is pending
                    and self._output_epoch == pending[2]
                    and self._state == TransportConnectionState.CONNECTED
                )
        except TimeoutError:
            return False
        finally:
            if self._playback_ack is pending:
                self._playback_ack = None

    def _receive_playback_ack(self, packet: rtc.DataPacket) -> None:
        pending = self._playback_ack
        if (
            pending is None
            or self._state != TransportConnectionState.CONNECTED
            or packet.topic != "xymphony.playback"
            or packet.participant is None
            or packet.participant.identity != self._expected_browser
            or not self.accepts_participant(packet.participant)
            or len(packet.data) > 4096
        ):
            return
        expected, future, epoch = pending
        if epoch != self._output_epoch or future.done():
            return
        try:
            payload = json.loads(packet.data)
        except (ValueError, UnicodeError, RecursionError):
            return
        if payload == {**expected, "type": "BrowserPlaybackAcknowledged"}:
            future.set_result(True)

    async def _setup_outgoing_audio(self, config: MediaTransportConfig) -> None:
        self._audio_source = rtc.AudioSource(
            self._output_sample_rate_hz, self._output_channels, queue_size_ms=200
        )
        self._local_audio_track = rtc.LocalAudioTrack.create_audio_track(
            "agent-voice",
            self._audio_source,
        )
        options = rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        await self._room.local_participant.publish_track(self._local_audio_track, options)
        logger.info(
            "livekit_outgoing_audio_ready",
            extra={"room": config.room_name, "identity": config.participant_identity},
        )

    async def _teardown_outgoing_audio(self) -> None:
        self._invalidate_playback_ack()
        self._output_epoch += 1
        self._output_turn_id = None
        source = self._audio_source
        self._audio_source = None
        self._local_audio_track = None
        if source is not None:
            source.clear_queue()
            await source.aclose()

    async def wait_for_audio_playout(self) -> None:
        """Wait only for the worker source queue, not browser playback."""
        source = self._audio_source
        epoch = self._output_epoch
        if source is not None:
            await source.wait_for_playout()
            if source is self._audio_source and epoch == self._output_epoch:
                self._output_turn_id = None

    def _register_room_handlers(self) -> None:
        if self._handlers_registered:
            return
        self._handlers_registered = True

        def current_room_name() -> str:
            return self._config.room_name if self._config else ""

        @self._room.on("data_received")
        def _on_data_received(packet: rtc.DataPacket) -> None:
            self._receive_playback_ack(packet)

        @self._room.on("participant_connected")
        def _on_participant_connected(participant: rtc.RemoteParticipant) -> None:
            asyncio.create_task(
                self._emit_participant(
                    TransportParticipantEvent(
                        kind=TransportParticipantEventKind.CONNECTED,
                        identity=participant.identity,
                        room_name=current_room_name(),
                    )
                )
            )

        @self._room.on("participant_disconnected")
        def _on_participant_disconnected(participant: rtc.RemoteParticipant) -> None:
            if participant.identity == self._expected_browser:
                self._invalidate_playback_ack()
            asyncio.create_task(
                self._emit_participant(
                    TransportParticipantEvent(
                        kind=TransportParticipantEventKind.LEFT,
                        identity=participant.identity,
                        room_name=current_room_name(),
                    )
                )
            )

        @self._room.on("disconnected")
        def _on_disconnected(_reason: rtc.DisconnectReason) -> None:
            asyncio.create_task(self._handle_room_disconnected())

        @self._room.on("connection_state_changed")
        def _on_connection_state_changed(state: rtc.ConnectionState) -> None:
            mapped = _map_connection_state(cast(int, state))
            asyncio.create_task(self._set_state(mapped))

        @self._room.on("track_subscribed")
        def _on_track_subscribed(
            track: rtc.Track,
            publication: rtc.RemoteTrackPublication,
            participant: rtc.RemoteParticipant,
        ) -> None:
            if track.kind != rtc.TrackKind.KIND_AUDIO:
                return
            if not self.accepts_participant(participant):
                return
            if track.sid in self._audio_tasks:
                return
            if self._expected_browser is not None and self._audio_tasks:
                return  # One owned microphone track, not a mix of simultaneous inputs.
            task = asyncio.create_task(self._consume_remote_audio(track, participant))
            self._audio_tasks[track.sid] = task

            def _remove_audio_task(completed: asyncio.Task[None]) -> None:
                if self._audio_tasks.get(track.sid) is completed:
                    self._audio_tasks.pop(track.sid, None)
                if not completed.cancelled() and completed.exception() is not None:
                    logger.warning("livekit_audio_task_failed")

            task.add_done_callback(_remove_audio_task)

        @self._room.on("track_unsubscribed")
        def _on_track_unsubscribed(
            track: rtc.Track,
            publication: rtc.RemoteTrackPublication,
            participant: rtc.RemoteParticipant,
        ) -> None:
            task = self._audio_tasks.pop(track.sid, None)
            if task is not None and not task.done():
                task.cancel()

    async def _consume_remote_audio(
        self,
        track: rtc.Track,
        participant: rtc.RemoteParticipant,
    ) -> None:
        room_name = self._config.room_name if self._config else ""
        identity = participant.identity
        detector = AudioActivityDetector(
            speech_start_ms=120, interruption_start_ms=240, silence_end_ms=1000
        )
        pending_frames: list[TransportAudioFrame] = []
        utterance_id: str | None = None
        stream = None
        try:
            # 50 x 20ms frames: at most one second of native input backlog.
            stream = rtc.AudioStream(track, sample_rate=16_000, num_channels=1, capacity=50)
            async for frame_event in stream:
                if self._state == TransportConnectionState.DISCONNECTED:
                    break
                if not self.accepts_participant(participant):
                    pending_frames.clear()
                    detector = AudioActivityDetector(
                        speech_start_ms=120, interruption_start_ms=240, silence_end_ms=1000
                    )
                    continue
                frame = frame_event.frame
                sample_rate = frame.sample_rate or 16_000
                channels = frame.num_channels or 1
                samples = frame.samples_per_channel
                duration_ms = int(samples * 1000 / sample_rate) if sample_rate else 0
                audio_frame = TransportAudioFrame(
                    participant_identity=identity,
                    room_name=room_name,
                    data=bytes(frame.data),
                    sample_rate_hz=sample_rate,
                    channels=channels,
                    duration_ms=duration_ms,
                )
                was_active = detector.active
                # A streamed answer can temporarily drain its source queue. It
                # remains assistant output until final playout or explicit clear.
                output_playing = self._output_turn_id is not None or bool(
                    self._audio_source is not None and self._audio_source.queued_duration > 0
                )
                was_pending = detector.onset_pending
                started, ended = detector.observe(
                    audio_frame.data,
                    duration_ms=duration_ms,
                    output_playing=output_playing,
                    interrupting=self._has_active_turn(),
                )
                if not was_pending and detector.onset_pending:
                    logger.info(
                        "livekit_activity_candidate",
                        extra={
                            "room": room_name,
                            "state": "activity_during_output" if output_playing else "activity",
                        },
                    )

                if started:
                    utterance_id = uuid4().hex
                    await self._emit_audio_input(
                        TransportAudioInputEvent(
                            kind=TransportAudioInputKind.STARTED,
                            participant_identity=identity,
                            room_name=room_name,
                            utterance_id=utterance_id,
                        )
                    )
                    logger.info(
                        "livekit_user_speech_started",
                        extra={
                            "participant": identity,
                            "room": room_name,
                            "state": "sustained_activity_during_output"
                            if output_playing
                            else "speech_onset",
                        },
                    )
                    pending_frames.append(audio_frame)
                    for pending_frame in pending_frames:
                        await self._emit_audio_frame(pending_frame)
                    pending_frames.clear()
                elif was_active:
                    await self._emit_audio_frame(audio_frame)
                elif detector.onset_pending:
                    # Retain onset audio so the STT stream receives the samples that
                    # caused speech to be detected, not only the frame after them.
                    pending_frames.append(audio_frame)
                else:
                    pending_frames.clear()

                if ended:
                    self._schedule_speech_end(
                        TransportAudioInputEvent(
                            kind=TransportAudioInputKind.ENDED,
                            participant_identity=identity,
                            room_name=room_name,
                            utterance_id=utterance_id,
                        )
                    )
                    # Let finalization consume the end boundary, then keep draining
                    # live microphone frames while STT/LLM/TTS work is in flight.
                    await asyncio.sleep(0)
                    logger.info(
                        "livekit_user_speech_ended",
                        extra={"participant": identity, "room": room_name},
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            await self._emit_error(
                "audio_ingestion_failed", "Audio ingestion failed", retryable=False
            )
            logger.exception(
                "livekit_audio_ingestion_failed",
                extra={"participant": identity, "room": room_name},
            )
        finally:
            if stream is not None:
                await stream.aclose()
            if detector.active:
                self._schedule_speech_end(
                    TransportAudioInputEvent(
                        kind=TransportAudioInputKind.ENDED,
                        participant_identity=identity,
                        room_name=room_name,
                        utterance_id=utterance_id,
                    )
                )
                await asyncio.sleep(0)
                logger.info(
                    "livekit_user_speech_ended_on_track_close",
                    extra={"participant": identity, "room": room_name},
                )

    async def _cancel_audio_tasks(self) -> None:
        self._audio_stopping = True
        tasks = list(self._audio_tasks.values()) + list(self._speech_tasks)
        self._audio_tasks.clear()
        self._speech_tasks.clear()
        for task in tasks:
            if task.done():
                continue
            task.cancel()
        try:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self._audio_stopping = False

    def _schedule_speech_end(self, event: TransportAudioInputEvent) -> None:
        # Speech completion includes the entire assistant response. Awaiting it
        # inside AudioStream blocks microphone consumption and replays stale audio.
        if self._audio_stopping:
            return
        if len(self._speech_tasks) >= 8:
            raise RuntimeError("Speech processing capacity exceeded")

        async def finish() -> None:
            try:
                await self._emit_audio_input(event)
            except asyncio.CancelledError:
                raise
            except Exception:
                await self._emit_error(
                    "audio_ingestion_failed", "Speech processing failed", retryable=False
                )

        task = asyncio.create_task(finish())
        self._speech_tasks.add(task)

        def completed(task: asyncio.Task[None]) -> None:
            self._speech_tasks.discard(task)
            if not task.cancelled() and task.exception() is not None:
                logger.warning("livekit_speech_completion_failed")

        task.add_done_callback(completed)

    async def _handle_room_disconnected(self) -> None:
        await self._cancel_audio_tasks()
        await self._teardown_outgoing_audio()
        await self._set_state(TransportConnectionState.DISCONNECTED)
        self._disconnect_event.set()

    async def _set_state(self, state: TransportConnectionState) -> None:
        if state != TransportConnectionState.CONNECTED:
            self._invalidate_playback_ack()
        self._state = state
        for handler in self._state_handlers:
            await _maybe_await(handler(state))

    async def _emit_participant(self, event: TransportParticipantEvent) -> None:
        for handler in self._participant_handlers:
            await _maybe_await(handler(event))

    async def _emit_audio_frame(self, frame: TransportAudioFrame) -> None:
        for handler in self._audio_frame_handlers:
            await _maybe_await(handler(frame))

    async def _emit_audio_input(self, event: TransportAudioInputEvent) -> None:
        for handler in self._audio_input_handlers:
            await _maybe_await(handler(event))

    async def _emit_error(self, code: str, message: str, *, retryable: bool) -> None:
        event = TransportErrorEvent(code=code, message=message, retryable=retryable)
        for handler in self._error_handlers:
            await _maybe_await(handler(event))


def _map_connection_state(state: int) -> TransportConnectionState:
    if state == rtc.ConnectionState.CONN_CONNECTED:
        return TransportConnectionState.CONNECTED
    if state == rtc.ConnectionState.CONN_RECONNECTING:
        return TransportConnectionState.RECONNECTING
    if state == rtc.ConnectionState.CONN_DISCONNECTED:
        return TransportConnectionState.DISCONNECTED
    return TransportConnectionState.CONNECTING


async def _maybe_await(result: Awaitable[None] | None) -> None:
    if result is not None:
        await result
