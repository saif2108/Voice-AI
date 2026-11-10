"""TTS provider registry unit tests."""

from __future__ import annotations

import pytest

from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_providers.registry import create_tts_provider


def test_registry_rejects_unknown_tts_provider() -> None:
    with pytest.raises(ProviderError) as exc_info:
        create_tts_provider("cartesia", voice_ref="voice")
    assert exc_info.value.code == ProviderErrorCode.INVALID_REQUEST


def test_registry_creates_elevenlabs_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        create_tts_provider("elevenlabs", voice_ref="voice_default")


@pytest.mark.parametrize("value", ["invalid", "nan", "inf", "0.4", "2.1", ""])
def test_sarvam_operator_pace_is_validated_without_exposing_input(monkeypatch, value):
    monkeypatch.setenv("SARVAM_API_KEY", "synthetic")
    monkeypatch.setenv("SARVAM_TTS_PACE", value)
    with pytest.raises(ValueError) as caught:
        create_tts_provider("sarvam", voice_ref="simran_en_customer")
    assert str(caught.value) == "SARVAM_TTS_PACE must be between 0.5 and 2.0"


def test_sarvam_operator_pace_does_not_affect_elevenlabs(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "synthetic")
    monkeypatch.setenv("SARVAM_TTS_PACE", "invalid")
    assert create_tts_provider("elevenlabs", voice_ref="voice_default").provider_key == "elevenlabs"
