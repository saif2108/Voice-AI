"""Deterministic PCM engineering fixtures, not recorded ground-truth speech."""

import math
import struct

import xymphony_realtime.activity_detector as activity


def tone(amplitude, bias=0):
    return struct.pack(
        "<320h",
        *[round(bias + amplitude * math.sin(2 * math.pi * 200 * i / 16000)) for i in range(320)],
    )


def starts(frames):
    detector = activity.AudioActivityDetector(speech_start_ms=120, interruption_start_ms=240)
    return sum(detector.observe(frame, duration_ms=20)[0] for frame in frames)


def raw_rms(data):
    samples = struct.unpack(f"<{len(data) // 2}h", data)
    return math.sqrt(sum(value * value for value in samples) / len(samples))


def test_dc_rejection_metrics_and_explicit_noise_echo_limitations(monkeypatch):
    silence = bytes(640)
    fixtures = {
        "silence": [silence] * 50,
        "dc_300": [tone(0, 300)] * 50,
        "dc_1200": [tone(0, 1200)] * 50,
        "dc_with_low_hum": [tone(80, 1200)] * 50,
        "low_hum": [tone(80)] * 50,
        "single_click": [tone(3000)] + [silence] * 49,
        "click_train": [tone(3000), silence] * 25,
        "sustained_loud_hum": [tone(600)] * 50,
    }
    quiet_and_normal_surrogates = [
        [tone(430)] * 50,
        [tone(1600)] * 50,
        [tone(430, 1200)] * 50,
    ]
    with monkeypatch.context() as baseline:
        baseline.setattr(activity, "_rms", raw_rms)
        before_false_starts = sum(starts(frames) for frames in fixtures.values())
        before_misses = sum(starts(frames) == 0 for frames in quiet_and_normal_surrogates)
    after_false_starts = sum(starts(frames) for frames in fixtures.values())
    after_misses = sum(starts(frames) == 0 for frames in quiet_and_normal_surrogates)
    assert (before_false_starts, after_false_starts) == (4, 1)  # Out of 8 fixtures.
    assert (before_misses, after_misses) == (0, 0)  # Out of 3 AC signal surrogates.
    assert starts(fixtures["sustained_loud_hum"]) == 1  # Still not a speech classifier.
    # The identical samples could be near-end speech or residual speaker echo.
    assert starts(quiet_and_normal_surrogates[1]) == 1


def test_dc_cannot_hold_an_active_utterance_open_and_quiet_onset_is_preserved():
    detector = activity.AudioActivityDetector(silence_end_ms=60)
    quiet = tone(430, 1200)
    assert detector.observe(quiet, duration_ms=20) == (False, False)
    assert detector.observe(quiet, duration_ms=20) == (True, False)
    for _ in range(2):
        assert detector.observe(tone(0, 1200), duration_ms=20) == (False, False)
    assert detector.observe(tone(0, 1200), duration_ms=20) == (False, True)


def test_empty_and_partial_pcm_are_safe():
    assert activity._rms(b"") == 0
    assert activity._rms(b"\xff") == 0
    assert activity._rms(struct.pack("<hh", 300, -300) + b"\xff") == 300
