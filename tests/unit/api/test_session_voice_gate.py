"""Browser token gating without database writes, rooms, or provider requests."""

from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from xymphony_api.config import Settings
from xymphony_api.errors import AppError
from xymphony_api.routes.sessions import start_session_voice
from xymphony_realtime.livekit_token import LiveKitParticipantToken


@pytest.mark.parametrize(
    "missing", ["voice_enabled", "livekit_url", "livekit_api_key", "livekit_api_secret"]
)
def test_disabled_voice_or_incomplete_livekit_stops_before_session_preparation(missing):
    values = dict(
        voice_enabled=True,
        livekit_url="wss://synthetic.test",
        livekit_api_key="synthetic",
        livekit_api_secret="synthetic",
    )
    values[missing] = False if missing == "voice_enabled" else None
    settings = Settings(_env_file=None, **values)
    service = Mock()
    with pytest.raises(AppError) as caught:
        start_session_voice(uuid4(), uuid4(), service, settings)
    assert caught.value.code == "livekit_not_configured"
    assert caught.value.status_code == 503
    service.prepare_voice_session.assert_not_called()


def test_browser_voice_gate_passes_with_missing_llm_and_tts_keys():
    settings = Settings(
        _env_file=None,
        voice_enabled=True,
        livekit_url="wss://synthetic.test",
        livekit_api_key="synthetic",
        livekit_api_secret="synthetic",
        groq_api_key=None,
        sarvam_api_key=None,
    )
    service = Mock()
    service.prepare_voice_session.return_value = "synthetic-room"
    token = LiveKitParticipantToken(
        url="wss://synthetic.test",
        room_name="synthetic-room",
        identity="synthetic-browser",
        token="synthetic-token",
    )
    project, session = uuid4(), uuid4()
    with patch("xymphony_api.routes.sessions.mint_participant_token", return_value=token):
        result = start_session_voice(project, session, service, settings)
    service.prepare_voice_session.assert_called_once_with(project, session)
    assert result.room_name == "synthetic-room"
