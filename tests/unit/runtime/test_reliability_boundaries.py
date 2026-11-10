"""Deterministic media races: no sockets, provider requests, or database writes."""

import asyncio
import struct
from threading import Event as ThreadEvent

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config, make_bridge
from tests.unit.runtime.pipeline_helpers import make_pipeline_runtime

from xymphony_contracts.enums import EventType
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_realtime.activity_detector import AudioActivityDetector
from xymphony_runtime import RuntimeInput
from xymphony_runtime.response_text import speech_response


async def test_database_settlement_cannot_delay_playback_clear():
    entered, release = ThreadEvent(), ThreadEvent()

    class Boundary:
        def begin(self, *_):
            pass

        def finish_failure(self, *_args, **_kwargs):
            entered.set()
            assert release.wait(5)

    class Transport(FakeMediaTransport):
        cleared = False

        def clear_audio_output(self):
            self.cleared = True

    transport = Transport()
    runtime = make_pipeline_runtime()
    runtime._turn_boundary = Boundary()
    bridge = make_bridge(runtime=runtime, transport=transport)
    bridge._register_runtime_listener()
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    try:
        await asyncio.wait_for(runtime.handle_input(RuntimeInput.cancel_turn()), 0.2)
        assert transport.cleared and runtime.current_turn_id is None
        await asyncio.to_thread(entered.wait, 1)
        assert runtime._settlement_tasks
    finally:
        release.set()
        await runtime.stop()


async def test_blocked_llm_is_cancelled_closed_and_cannot_speak():
    entered, closed = asyncio.Event(), asyncio.Event()

    class Blocked(FakeLLMProvider):
        async def stream(self, request, *, cancel):
            try:
                entered.set()
                await asyncio.Event().wait()
                yield  # Never reachable; creates an async generator.
            finally:
                closed.set()

    runtime = make_pipeline_runtime(llm_provider=Blocked())
    await runtime.start()
    task = asyncio.create_task(runtime.handle_input(RuntimeInput.text_input("synthetic")))
    await asyncio.wait_for(entered.wait(), 1)
    await runtime.handle_input(RuntimeInput.cancel_turn())
    await asyncio.wait_for(task, 1)
    assert closed.is_set() and not runtime._tts_provider.requests
    await runtime.stop()


async def test_turn_remains_interruptible_until_local_playout_finishes():
    queued, finish = asyncio.Event(), asyncio.Event()

    class Transport(FakeMediaTransport):
        async def wait_for_audio_playout(self):
            queued.set()
            await finish.wait()

    runtime = make_pipeline_runtime()
    transport = Transport()
    bridge = make_bridge(runtime=runtime, transport=transport)
    bridge_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    task = asyncio.create_task(runtime.handle_input(RuntimeInput.text_input("synthetic")))
    await asyncio.wait_for(queued.wait(), 1)
    turn = runtime.current_turn
    assert turn is not None and runtime.delivery_status(turn.id) == "queued"
    assert transport.published_output_frames
    await runtime.handle_input(RuntimeInput.cancel_turn())
    await task
    assert runtime.delivery_status(turn.id) == "interrupted_delivery_uncertain"
    assert not any(t.state.value == "completed" for t in runtime.turns)
    finish.set()
    await bridge.shutdown()
    await bridge_task


@pytest.mark.parametrize("notice_fails", [False, True])
async def test_completed_delivery_is_local_playout_not_human_heard(notice_fails):
    class Transport(FakeMediaTransport):
        async def wait_for_audio_playout(self):
            pass

        async def publish_runtime_event(self, payload):
            if notice_fails:
                raise ConnectionError("synthetic notification failure")

    runtime = make_pipeline_runtime()
    transport = Transport()
    bridge = make_bridge(runtime=runtime, transport=transport)
    bridge_task = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    await runtime.handle_input(RuntimeInput.text_input("synthetic"))
    assert transport.published_output_frames
    assert runtime.delivery_status(runtime.turns[-1].id) == "local_playout_completed"
    await bridge.shutdown()
    await bridge_task


@pytest.mark.parametrize(
    "code", [ProviderErrorCode.AUTH, ProviderErrorCode.RATE_LIMIT, ProviderErrorCode.TIMEOUT]
)
async def test_handled_llm_error_is_error_in_enclosing_spans(code):
    class Recorder:
        items = []

        def record(self, item):
            self.items.append(item)

    provider = FakeLLMProvider(
        fail_with=ProviderError(
            code=code, provider_key="fake", message="synthetic", retryable=False
        )
    )
    runtime = make_pipeline_runtime(llm_provider=provider)
    recorder = Recorder()
    runtime._operation_recorder = recorder
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("synthetic"))
    summaries = [s for s in recorder.items if s.kind in {"llm.call", "agent.turn"}]
    assert summaries and all(s.status == "error" for s in summaries)
    assert not runtime._tts_provider.requests
    await runtime.stop()


@pytest.mark.parametrize(
    "frames,playing,expected", [(2, False, True), (2, True, False), (6, True, True)]
)
def test_activity_confirmation_preserves_quiet_short_speech(frames, playing, expected):
    detector = AudioActivityDetector()
    pcm = struct.pack("<hh", 300, -300) * 160
    starts = [
        detector.observe(pcm, duration_ms=20, output_playing=playing)[0] for _ in range(frames)
    ]
    assert any(starts) is expected


def test_brief_output_noise_candidate_does_not_interrupt():
    detector = AudioActivityDetector()
    noise = struct.pack("<hh", 2000, -2000) * 160
    assert not detector.observe(noise, duration_ms=20, output_playing=True)[0]
    assert detector.onset_pending
    assert not detector.observe(bytes(640), duration_ms=20, output_playing=True)[0]
    assert not detector.onset_pending and not detector.active


@pytest.mark.parametrize("data", ['{"tool":"private", "args":{"amount":200}}', "[1,2,3]"])
def test_structured_payload_is_not_read_aloud(data):
    result = speech_response(data)
    assert "review the text response" in result
    assert "private" not in result and "200" not in result


def test_business_identifiers_numbers_and_email_survive_speech():
    text = "AURORA-4827: 22 October 2026, 10:30, INR 1,250. Email a@example.test."
    assert speech_response(text) == text


async def test_connect_failure_propagates_and_does_not_leave_runtime_active():
    transport = FakeMediaTransport()
    transport.fail_on_connect = True
    bridge = make_bridge(transport=transport)
    with pytest.raises(RuntimeError, match="voice_transport_start_failed"):
        await bridge.run(bridge_transport_config())
    assert not bridge.runtime.running
    assert any(e.type == EventType.ERROR for e in bridge.runtime_events)


async def test_stale_speech_end_cannot_finalize_a_new_utterance():
    from tests.unit.runtime.voice_helpers import make_voice_runtime

    from xymphony_contracts.media_transport import TransportAudioInputEvent, TransportAudioInputKind

    runtime = make_voice_runtime()
    bridge = make_bridge(runtime=runtime)
    await runtime.start()
    for utterance in ("first", "second"):
        await bridge._on_transport_audio_input(
            TransportAudioInputEvent(
                kind=TransportAudioInputKind.STARTED,
                participant_identity="browser",
                room_name="synthetic",
                utterance_id=utterance,
            )
        )
    current = runtime.current_turn_id
    # A duplicate old onset must not cancel the second turn either.
    await bridge._on_transport_audio_input(
        TransportAudioInputEvent(
            kind=TransportAudioInputKind.STARTED,
            participant_identity="browser",
            room_name="synthetic",
            utterance_id="first",
        )
    )
    assert runtime.current_turn_id == current and len(runtime.turns) == 2
    await bridge._on_transport_audio_input(
        TransportAudioInputEvent(
            kind=TransportAudioInputKind.ENDED,
            participant_identity="browser",
            room_name="synthetic",
            utterance_id="first",
        )
    )
    assert runtime.current_turn_id == current
    assert current is not None and not runtime.current_turn.state.is_terminal
    assert not any(
        event.type == EventType.USER_SPEECH_ENDED and event.turn_id == current
        for event in runtime.admitted_events
    )
    await runtime.stop()


async def test_voice_capture_does_not_wait_for_durable_admission():
    from tests.unit.runtime.voice_helpers import make_voice_runtime

    class Boundary:
        def begin(self, *_):
            pytest.fail("Capture must not perform durable business admission")

    runtime = make_voice_runtime()
    runtime._turn_boundary = Boundary()
    await runtime.start()
    await runtime.handle_input(RuntimeInput.user_speech_started())
    assert runtime.current_turn_id is not None
    await runtime.handle_input(RuntimeInput.audio_frame(bytes(640), duration_ms=20))
    await runtime.stop()


async def test_audio_grant_reduces_checks_but_expires_before_authority():
    from xymphony_runtime.audio_grant import AudioOwnershipGrant

    calls = []
    now = [1.0]

    async def verify():
        calls.append(now[0])
        return 0.04

    grant = AudioOwnershipGrant(verify, clock=lambda: now[0])
    for _ in range(20):
        await grant()
    assert len(calls) == 1
    now[0] += 0.041
    await grant()
    assert len(calls) == 2


async def test_slow_or_failed_verification_never_extends_audio_grant():
    from xymphony_runtime.audio_grant import AudioOwnershipGrant

    now = [1.0]

    async def slow():
        now[0] += 1
        return 10

    grant = AudioOwnershipGrant(slow, clock=lambda: now[0])
    await grant()
    assert grant.expires < now[0]

    async def denied():
        raise PermissionError("ownership_lost")

    grant.verify = denied
    with pytest.raises(PermissionError):
        await grant()
    assert grant.expires == 0


async def test_fenced_final_answer_code_is_kept_for_display_but_not_spoken():
    from tests.unit.runtime.test_conversation_persistence import make_conversation_runtime

    from xymphony_runtime.conversation import message_text

    runtime, _, conversation = make_conversation_runtime(
        llm_provider=FakeLLMProvider(
            chunks=[
                "Review the displayed details.\n```json\n"
                '{"internal":"not conversational speech"}\n```'
            ]
        )
    )
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("synthetic formatting test"))
    synthesis = runtime._tts_provider.requests[0].text
    assert synthesis == "Review the displayed details."
    messages = conversation.list_messages(runtime.context.session_id)
    assert '"internal"' in message_text(messages[-1])
    assert messages[-1].parts[0].metadata["synthesis_text"] == synthesis
    await runtime.stop()


async def test_cancel_during_owner_check_cannot_submit_a_frame_after_invalidation():
    entered, blocked = asyncio.Event(), asyncio.Event()
    runtime = make_pipeline_runtime()

    async def audio_guard():
        entered.set()
        await blocked.wait()

    runtime._audio_execution_guard = audio_guard
    transport = FakeMediaTransport()
    bridge = make_bridge(runtime=runtime, transport=transport)
    worker = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    task = asyncio.create_task(runtime.handle_input(RuntimeInput.text_input("synthetic")))
    await asyncio.wait_for(entered.wait(), 1)
    await runtime.handle_input(RuntimeInput.cancel_turn())
    await task
    assert not transport.published_output_frames
    blocked.set()
    await bridge.shutdown()
    await worker
