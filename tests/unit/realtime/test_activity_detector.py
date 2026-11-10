"""Tests for PCM voice activity detection used by the LiveKit adapter."""

import struct
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import cast

import pytest
from livekit import rtc

from xymphony_contracts.media_transport import (
    MediaTransportConfig,
    TransportAudioFrame,
    TransportAudioInputKind,
    TransportConnectionState,
)
from xymphony_realtime.activity_detector import AudioActivityDetector
from xymphony_realtime.livekit_transport import LiveKitMediaTransport


def _pcm(value: int, samples: int = 320) -> bytes:
    return struct.pack(f"<{samples}h", *([value, -value] * (samples // 2)))


def test_silence_does_not_start_speech() -> None:
    detector = AudioActivityDetector()

    assert detector.observe(_pcm(0), duration_ms=20) == (False, False)
    assert detector.active is False


def test_speech_requires_onset_duration_and_silence_ends_it() -> None:
    detector = AudioActivityDetector()
    voice = _pcm(1200)
    silence = _pcm(0)

    assert detector.observe(voice, duration_ms=20) == (False, False)
    assert detector.observe(voice, duration_ms=20) == (True, False)
    assert detector.active is True
    assert detector.observe(silence, duration_ms=699) == (False, False)
    assert detector.observe(silence, duration_ms=1) == (False, True)
    assert detector.active is False


def test_continuous_audio_has_a_bounded_speech_turn() -> None:
    detector = AudioActivityDetector(max_speech_ms=100)
    assert detector.observe(_pcm(1200), duration_ms=40) == (True, False)
    assert detector.observe(_pcm(1200), duration_ms=100) == (False, True)
    assert not detector.active
    assert detector.observe(_pcm(1200), duration_ms=40) == (True, False)


def test_quieter_speech_starts_but_a_short_click_does_not() -> None:
    detector = AudioActivityDetector()
    quiet_voice = _pcm(300)

    assert detector.observe(quiet_voice, duration_ms=20) == (False, False)
    assert detector.observe(quiet_voice, duration_ms=20) == (True, False)
    assert detector.active is True

    detector = AudioActivityDetector()
    assert detector.observe(quiet_voice, duration_ms=20) == (False, False)
    assert detector.observe(_pcm(0), duration_ms=20) == (False, False)
    assert detector.active is False


def test_short_noise_does_not_accumulate_across_silence() -> None:
    detector = AudioActivityDetector()

    assert detector.observe(_pcm(1200), duration_ms=20) == (False, False)
    assert detector.observe(_pcm(0), duration_ms=20) == (False, False)
    assert detector.observe(_pcm(1200), duration_ms=20) == (False, False)
    assert detector.active is False


def test_new_speech_after_silence_starts_another_interval() -> None:
    detector = AudioActivityDetector()
    voice = _pcm(1200)
    silence = _pcm(0)

    detector.observe(voice, duration_ms=40)
    assert detector.active is True
    assert detector.observe(silence, duration_ms=700) == (False, True)
    assert detector.observe(voice, duration_ms=40) == (True, False)
    assert detector.active is True


@pytest.mark.asyncio
@pytest.mark.parametrize("active_turn", [False, True])
async def test_livekit_transport_emits_vad_boundaries_and_only_forwards_speech_interval(
    monkeypatch: pytest.MonkeyPatch,
    active_turn: bool,
) -> None:
    voice = _pcm(1200)
    silence = _pcm(0)
    brief_activity = [voice, voice, silence] * 5
    speech = [voice] * (12 if active_turn else 6)
    frames = brief_activity + speech + [silence] * 40 + speech + [silence] * 50 + speech

    async def audio_stream(*_args: object, **_kwargs: object) -> AsyncIterator[object]:
        for data in frames:
            yield SimpleNamespace(
                frame=SimpleNamespace(
                    sample_rate=16_000,
                    num_channels=1,
                    samples_per_channel=320,
                    data=data,
                )
            )

    monkeypatch.setattr(
        "xymphony_realtime.livekit_transport.rtc.AudioStream",
        lambda *_args, **_kwargs: audio_stream(),
    )
    transport = LiveKitMediaTransport()
    transport.set_active_turn_check(lambda: active_turn)
    transport._state = TransportConnectionState.CONNECTED  # noqa: SLF001
    transport._config = MediaTransportConfig(  # noqa: SLF001
        url="wss://example.livekit.cloud",
        room_name="test-room",
        participant_identity="worker",
        token="test-token",
    )
    activity: list[str] = []
    received: list[TransportAudioFrame] = []
    transport.on_audio_input(lambda event: activity.append(event.kind.value))
    transport.on_audio_frame(lambda frame: received.append(frame))

    await transport._consume_remote_audio(  # noqa: SLF001
        track=cast(rtc.Track, SimpleNamespace()),
        participant=cast(rtc.RemoteParticipant, SimpleNamespace(identity="browser-user")),
    )

    assert activity == [
        TransportAudioInputKind.STARTED.value,
        TransportAudioInputKind.ENDED.value,
        TransportAudioInputKind.STARTED.value,
        TransportAudioInputKind.ENDED.value,
    ]
    assert len(received) == len(frames) - len(brief_activity)
    assert received[0].data == voice
    assert received[-1].data == voice
