"""Synthetic PCM only: queue gaps are not end-of-reply or proof of user intent."""

import asyncio
import struct
from types import SimpleNamespace

from tests.unit.runtime.bridge_helpers import bridge_transport_config

from xymphony_contracts.media_transport import (
    TransportAudioInputKind,
    TransportAudioOutputFrame,
    TransportConnectionState,
)
from xymphony_realtime.livekit_transport import LiveKitMediaTransport


class Source:
    queued_duration = 0.0

    def __init__(self):
        self.cleared = 0

    async def capture_frame(self, _frame):
        pass

    def clear_queue(self):
        self.cleared += 1

    async def wait_for_playout(self):
        pass


def output(turn="answer"):
    return TransportAudioOutputFrame(
        room_name="synthetic",
        data=bytes(640),
        sample_rate_hz=16000,
        channels=1,
        duration_ms=20,
        chunk_index=0,
        turn_id=turn,
    )


async def setup():
    transport = LiveKitMediaTransport()
    transport._state = TransportConnectionState.CONNECTED
    transport._config = bridge_transport_config()
    transport._audio_source = Source()
    await transport.publish_audio_output(output())
    return transport


async def feed(transport, monkeypatch, frames):
    async def source(*_args, **_kwargs):
        for data in frames:
            yield SimpleNamespace(
                frame=SimpleNamespace(
                    sample_rate=16000, num_channels=1, samples_per_channel=320, data=data
                )
            )

    monkeypatch.setattr("xymphony_realtime.livekit_transport.rtc.AudioStream", source)
    await transport._consume_remote_audio(SimpleNamespace(), SimpleNamespace(identity="browser"))
    await transport._cancel_audio_tasks()


async def test_playback_gap_transient_does_not_become_an_interruption(monkeypatch):
    transport = await setup()
    boundaries = []
    transport.on_audio_input(lambda event: boundaries.append(event.kind))
    transient = struct.pack("<hh", 1000, -1000) * 160
    # The source drained between TTS chunks but synthesis has not finished.
    assert transport._audio_source.queued_duration == 0
    await feed(transport, monkeypatch, [transient] * 6 + [bytes(640)] * 40)
    assert not boundaries and transport._output_turn_id == "answer"
    await transport.wait_for_audio_playout()
    assert transport._output_turn_id is None
    # The same short input remains accepted after playback really completes.
    await feed(transport, monkeypatch, [transient] * 6)
    assert boundaries[0] == TransportAudioInputKind.STARTED


async def test_assistant_playback_with_silent_or_low_noise_microphone_does_not_interrupt(
    monkeypatch,
):
    transport = await setup()
    boundaries = []
    transport.on_audio_input(lambda event: boundaries.append(event.kind))
    noise = struct.pack("<hh", 100, -100) * 160
    await feed(transport, monkeypatch, [noise] * 50 + [bytes(640)] * 50)
    assert not boundaries and transport._output_turn_id == "answer"


async def test_confirmed_sustained_input_preserves_onset_and_clears_promptly(monkeypatch):
    transport = await setup()
    boundaries, captured = [], []

    def started(event):
        boundaries.append(event.kind)
        if event.kind == TransportAudioInputKind.STARTED:
            transport.clear_audio_output()

    transport.on_audio_input(started)
    transport.on_audio_frame(lambda frame: captured.append(frame.data))
    voice = struct.pack("<hh", 1000, -1000) * 160
    await feed(transport, monkeypatch, [voice] * 12)
    assert boundaries[0] == TransportAudioInputKind.STARTED
    assert captured == [voice] * 12 and transport._audio_source.cleared == 1
    assert transport._output_turn_id is None


async def test_sustained_echo_is_not_distinguishable_from_speech_by_rms(monkeypatch):
    # Deliberately documents the unsupported classification: identical residual
    # speaker PCM and near-end user PCM produce the same detector decision.
    transport = await setup()
    boundaries = []
    transport.on_audio_input(lambda event: boundaries.append(event.kind))
    residual_speech = struct.pack("<hh", 1000, -1000) * 160
    await feed(transport, monkeypatch, [residual_speech] * 12)
    assert TransportAudioInputKind.STARTED in boundaries


async def test_old_playout_completion_cannot_end_a_new_output_epoch():
    transport = await setup()
    entered, finish = asyncio.Event(), asyncio.Event()

    async def wait():
        entered.set()
        await finish.wait()

    transport._audio_source.wait_for_playout = wait
    old = asyncio.create_task(transport.wait_for_audio_playout())
    await entered.wait()
    transport.clear_audio_output()
    await transport.publish_audio_output(output("replacement"))
    finish.set()
    await old
    assert transport._output_turn_id == "replacement"


async def test_announcement_finishes_the_same_output_lifecycle_without_a_real_room():
    from tests.unit.runtime.bridge_helpers import make_bridge
    from tests.unit.runtime.pipeline_helpers import make_pipeline_runtime

    transport = await setup()
    transport.clear_audio_output()
    runtime = make_pipeline_runtime()
    bridge = make_bridge(runtime=runtime, transport=transport)
    bridge._transport_config = transport._config
    await runtime.start()
    await bridge.announce("Synthetic announcement")
    assert transport._output_turn_id is None
    assert not runtime.turns
    await runtime.stop()
