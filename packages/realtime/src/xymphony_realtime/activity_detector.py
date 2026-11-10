"""Small energy-based voice activity detector for incoming PCM audio."""

from __future__ import annotations

import math
import struct


class AudioActivityDetector:
    """Gate activity using DC-rejected PCM energy, not a speech/echo classifier."""

    def __init__(
        self,
        *,
        # Keep the floor low enough for close-mic speech at reduced input
        # gain. The onset duration below still filters isolated clicks.
        threshold_rms: float = 250.0,
        speech_start_ms: int = 40,
        interruption_start_ms: int = 120,
        silence_end_ms: int = 700,
        max_speech_ms: int = 45_000,
    ) -> None:
        self._threshold_rms = threshold_rms
        self._speech_start_ms = speech_start_ms
        self._interruption_start_ms = interruption_start_ms
        self._silence_end_ms = silence_end_ms
        self._max_speech_ms = max_speech_ms
        self._active_ms = 0
        self._speech_ms = 0
        self._silence_ms = 0
        self.active = False

    @property
    def onset_pending(self) -> bool:
        """Whether recent voiced frames are being retained for onset confirmation."""
        return not self.active and self._speech_ms > 0

    def observe(
        self,
        data: bytes,
        *,
        duration_ms: int,
        interrupting: bool = False,
        output_playing: bool = False,
    ) -> tuple[bool, bool]:
        """Return ``(started, ended)`` for this frame, if a boundary was crossed."""
        speech = _rms(data) >= self._threshold_rms
        started = False
        ended = False

        if self.active:
            self._active_ms += duration_ms
            self._silence_ms = 0 if speech else self._silence_ms + duration_ms
            if self._silence_ms >= self._silence_end_ms or self._active_ms >= self._max_speech_ms:
                self.active = False
                self._active_ms = 0
                self._speech_ms = 0
                self._silence_ms = 0
                ended = True
        elif speech:
            self._speech_ms += duration_ms
            # Preserve the low energy floor and short input in listening mode.
            # During an active turn or local output require sustained activity;
            # this rejects brief clicks, but is not an echo/speech classifier.
            confirmation_ms = (
                max(self._speech_start_ms, self._interruption_start_ms)
                if interrupting or output_playing
                else self._speech_start_ms
            )
            if self._speech_ms >= confirmation_ms:
                self.active = True
                self._active_ms = 0
                self._speech_ms = 0
                started = True
        else:
            self._speech_ms = 0

        return started, ended


def _rms(data: bytes) -> float:
    sample_bytes = len(data) - (len(data) % 2)
    if sample_bytes == 0:
        return 0.0
    # Constant microphone bias is not acoustic activity. Center each frame so
    # a DC offset cannot open STT or hide the end of an utterance. This does not
    # distinguish sustained noise or speaker echo from near-end speech.
    samples = [sample for (sample,) in struct.iter_unpack("<h", data[:sample_bytes])]
    mean = sum(samples) / len(samples)
    return math.sqrt(sum((sample - mean) ** 2 for sample in samples) / len(samples))
