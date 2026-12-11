import asyncio

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config

from xymphony_contracts.media_transport import TransportConnectionState
from xymphony_realtime import LiveKitMediaTransport


@pytest.mark.asyncio
async def test_livekit_connect_timeout_emits_error_and_failed_state(monkeypatch):
    transport = LiveKitMediaTransport()
    errors = []
    transport.on_error(errors.append)

    async def stalled_connect(*args, **kwargs):
        await asyncio.Event().wait()

    monkeypatch.setattr(transport.room, "connect", stalled_connect)
    monkeypatch.setattr("xymphony_realtime.livekit_transport._CONNECT_TIMEOUT_SECONDS", 0.01)
    with pytest.raises(TimeoutError):
        await transport.connect(bridge_transport_config())
    assert transport.connection_state == TransportConnectionState.FAILED
    assert errors[0].code == "connect_failed"
    assert "timed out" in errors[0].message


@pytest.mark.asyncio
async def test_livekit_notifies_participants_already_present_at_join(monkeypatch):
    from types import SimpleNamespace

    from xymphony_contracts.media_transport import TransportParticipantEventKind

    transport = LiveKitMediaTransport()
    participants = []
    transport.on_participant_event(participants.append)

    async def connected(*args, **kwargs):
        transport.room._remote_participants["existing-browser"] = SimpleNamespace(
            identity="existing-browser"
        )

    async def setup(*args):
        pass

    monkeypatch.setattr(transport.room, "connect", connected)
    monkeypatch.setattr(transport, "_setup_outgoing_audio", setup)
    await transport.connect(bridge_transport_config())
    assert len(participants) == 1
    assert participants[0].kind == TransportParticipantEventKind.CONNECTED
    assert participants[0].identity == "existing-browser"
    assert participants[0].room_name == bridge_transport_config().room_name
    assert transport.connection_state == TransportConnectionState.CONNECTED
