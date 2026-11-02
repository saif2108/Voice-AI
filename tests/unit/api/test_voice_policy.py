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
