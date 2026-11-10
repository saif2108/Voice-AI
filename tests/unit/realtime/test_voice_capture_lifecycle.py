"""No network: microphone capture must continue while an assistant turn is slow."""

import asyncio
import struct
from types import SimpleNamespace

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config

from xymphony_contracts.media_transport import TransportAudioInputKind, TransportConnectionState
from xymphony_realtime.livekit_transport import LiveKitMediaTransport


async def test_slow_response_does_not_block_live_audio_reader(monkeypatch):
    transport = LiveKitMediaTransport()
    transport._state = TransportConnectionState.CONNECTED
    transport._config = bridge_transport_config()
    entered = asyncio.Event()
    never = asyncio.Event()
    drained = []
    voice = struct.pack("<hh", 1000, -1000) * 160
    frames = [voice] * 6 + [bytes(640)] * 55

    async def source(*_args, **_kwargs):
        for i, data in enumerate(frames):
            drained.append(i)
            yield SimpleNamespace(
                frame=SimpleNamespace(
                    sample_rate=16000, num_channels=1, samples_per_channel=320, data=data
                )
            )

    async def handler(event):
        if event.kind == TransportAudioInputKind.ENDED:
            entered.set()
            await never.wait()

    monkeypatch.setattr("xymphony_realtime.livekit_transport.rtc.AudioStream", source)
    transport.on_audio_input(handler)
    await asyncio.wait_for(
        transport._consume_remote_audio(
            SimpleNamespace(), SimpleNamespace(identity="synthetic-browser")
        ),
        1,
    )
    assert entered.is_set()
    assert len(drained) == len(frames)
    assert len(transport._speech_tasks) == 1
    await transport._cancel_audio_tasks()
    assert not transport._speech_tasks


async def test_interruption_clears_livekit_playback_queue():
    transport = LiveKitMediaTransport()
    cleared = []
    transport._audio_source = SimpleNamespace(clear_queue=lambda: cleared.append(True))
    transport.clear_audio_output()
    assert cleared == [True]


async def test_disconnect_does_not_start_a_final_response(monkeypatch):
    transport = LiveKitMediaTransport()
    transport._state = TransportConnectionState.CONNECTED
    transport._config = bridge_transport_config()
    started = asyncio.Event()
    boundaries = []

    async def source(*_args, **_kwargs):
        yield SimpleNamespace(
            frame=SimpleNamespace(
                sample_rate=16000,
                num_channels=1,
                samples_per_channel=1920,
                data=struct.pack("<hh", 1000, -1000) * 960,
            )
        )
        await asyncio.Event().wait()

    async def handler(event):
        boundaries.append(event.kind)
        started.set()

    monkeypatch.setattr("xymphony_realtime.livekit_transport.rtc.AudioStream", source)
    transport.on_audio_input(handler)
    task = asyncio.create_task(
        transport._consume_remote_audio(
            SimpleNamespace(),
            SimpleNamespace(identity="synthetic-browser"),
        )
    )
    transport._audio_tasks["synthetic-track"] = task
    await asyncio.wait_for(started.wait(), 1)
    await transport._cancel_audio_tasks()
    assert task.done() and not transport._speech_tasks
    assert boundaries == [TransportAudioInputKind.STARTED]


@pytest.mark.parametrize("data,rate", [(b"\0", 16000), (bytes(640), 24000)])
async def test_invalid_pcm_cannot_be_silently_reported_as_published(data, rate):
    from xymphony_contracts.media_transport import TransportAudioOutputFrame

    transport = LiveKitMediaTransport()
    transport._state = TransportConnectionState.CONNECTED
    calls = []

    async def capture(_):
        calls.append(True)

    transport._audio_source = SimpleNamespace(capture_frame=capture)
    frame = TransportAudioOutputFrame(
        room_name="synthetic",
        data=data,
        sample_rate_hz=rate,
        channels=1,
        duration_ms=20,
        chunk_index=0,
        turn_id="turn",
    )
    with pytest.raises(ValueError):
        await transport.publish_audio_output(frame)
    assert not calls


async def test_disconnected_output_is_a_delivery_failure_not_success():
    from xymphony_contracts.media_transport import TransportAudioOutputFrame

    transport = LiveKitMediaTransport()
    frame = TransportAudioOutputFrame(
        room_name="synthetic",
        data=bytes(640),
        sample_rate_hz=16000,
        channels=1,
        duration_ms=20,
        chunk_index=0,
        turn_id="turn",
    )
    with pytest.raises(ConnectionError, match="voice_output_disconnected"):
        await transport.publish_audio_output(frame)


async def test_late_source_close_cannot_clear_a_replacement():
    transport = LiveKitMediaTransport()
    entered, release = asyncio.Event(), asyncio.Event()

    async def close():
        entered.set()
        await release.wait()

    transport._audio_source = SimpleNamespace(clear_queue=lambda: None, aclose=close)
    task = asyncio.create_task(transport._teardown_outgoing_audio())
    await entered.wait()
    replacement = SimpleNamespace()
    transport._audio_source = replacement
    release.set()
    await task
    assert transport._audio_source is replacement
