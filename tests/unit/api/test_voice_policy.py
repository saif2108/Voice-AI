from importlib import import_module
from uuid import uuid4

import pytest

from xymphony_api.config import Settings
from xymphony_api.voice_policy import VoicePolicy, browser_identity, pending_expired


@pytest.mark.parametrize("enabled,configured", [(False, True), (True, False), (False, False)])
def test_denied_execution_is_explicit(enabled, configured):
    with pytest.raises(PermissionError, match="voice_execution_disabled"):
        VoicePolicy(enabled, configured).require_execution()


def test_allowed_policy_and_typed_room_identity():
    VoicePolicy(True, True).require_execution()
    attempt = uuid4()
    room = f"xymphony-voice-{uuid4().hex}-{attempt.hex}-100"
    assert browser_identity(room) == "browser-" + attempt.hex
    assert pending_expired(room, 146)
    assert not pending_expired(room, 144)
    assert browser_identity("unowned-room") is None


def test_dispatcher_disabled_never_opens_database(monkeypatch):
    main = import_module("xymphony_runtime_worker.main")

    monkeypatch.setattr(main, "Settings", lambda: Settings(_env_file=None, voice_enabled=False))
    monkeypatch.setattr(main, "get_session_factory", lambda *_: pytest.fail("unexpected database"))
    assert main.pending_voice_sessions() == []


async def test_direct_worker_disabled_never_opens_database(monkeypatch):
    main = import_module("xymphony_runtime_worker.main")

    monkeypatch.setattr(main, "Settings", lambda: Settings(_env_file=None, voice_enabled=False))
    monkeypatch.setattr(main, "get_session_factory", lambda *_: pytest.fail("unexpected database"))
    with pytest.raises(PermissionError, match="voice_execution_disabled"):
        await main.run_worker(room=None, identity="synthetic", session_id=uuid4())


def test_browser_token_supports_ack_data_without_broadening_room_or_media_scope():
    import base64
    import json
    from types import SimpleNamespace

    from xymphony_api.routes.sessions import VoiceConnectionRequest, start_session_voice

    project, session_id, connection = uuid4(), uuid4(), uuid4()
    room = f"xymphony-voice-{session_id.hex}-{connection.hex}-100"
    service = SimpleNamespace(prepare_voice_session=lambda *_args, **_kwargs: room)
    settings = Settings(
        _env_file=None,
        voice_enabled=True,
        livekit_url="wss://synthetic.invalid",
        livekit_public_url="wss://browser.synthetic.invalid",
        livekit_api_key="synthetic-key",
        livekit_api_secret="offline-signing-secret-not-for-production",
    )
    result = start_session_voice(
        project, session_id, service, settings, VoiceConnectionRequest(connection_id=connection)
    )
    claims = json.loads(base64.urlsafe_b64decode(result.token.split(".")[1] + "=="))
    assert result.url == "wss://browser.synthetic.invalid"
    assert settings.livekit_url == "wss://synthetic.invalid"
    assert claims["sub"] == "browser-" + connection.hex
    assert claims["video"]["room"] == room and claims["video"]["roomJoin"]
    assert claims["video"]["canPublishSources"] == ["microphone"]
    assert claims["video"]["canPublishData"] is True
    assert claims["exp"] - claims["nbf"] == 600


@pytest.mark.parametrize(
    "url",
    ["file:///tmp", "ws://user:secret@localhost", "ws://localhost/path", "ws://localhost?secret=x"],
)
def test_public_livekit_address_rejects_non_origin_or_credential_urls(url):
    with pytest.raises(ValueError, match="LIVEKIT_PUBLIC_URL"):
        Settings(_env_file=None, livekit_public_url=url)
