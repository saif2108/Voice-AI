"""Offline SDK packet fixtures: observations are not acoustic delivery receipts."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config

from xymphony_contracts.media_transport import TransportConnectionState
from xymphony_realtime.livekit_transport import LiveKitMediaTransport

SCOPE = {
    "session_id": "session",
    "turn_id": "turn",
    "output_generation": "turn",
    "assignment_generation": "7",
    "connection_id": "dev-room",
}


def configured():
    transport = LiveKitMediaTransport()
    transport.require_browser_participant("owned-browser")
    transport._config = bridge_transport_config()
    transport._state = TransportConnectionState.CONNECTED
    sent = []

    async def publish(data, **kwargs):
        sent.append((json.loads(data), kwargs))

    transport._room = SimpleNamespace(local_participant=SimpleNamespace(publish_data=publish))
    return transport, sent


async def begin(transport, sent):
    task = asyncio.create_task(transport.request_browser_playback_ack(SCOPE))
    await asyncio.sleep(0)
    assert sent
    return task, {**sent[-1][0], "type": "BrowserPlaybackAcknowledged"}


def packet(payload, identity="owned-browser", topic="xymphony.playback"):
    return SimpleNamespace(
        data=json.dumps(payload).encode(),
        participant=SimpleNamespace(identity=identity),
        topic=topic,
    )


async def test_valid_ack_is_targeted_and_single_use():
    transport, sent = configured()
    task, response = await begin(transport, sent)
    assert sent[0][1] == {
        "reliable": True,
        "topic": "xymphony.runtime",
        "destination_identities": ["owned-browser"],
    }
    assert len(response["ack_id"]) >= 32
    transport._receive_playback_ack(packet(response))
    transport._receive_playback_ack(packet(response))
    assert await task is True
    assert transport._playback_ack is None
    replacement, new_response = await begin(transport, sent)
    assert new_response["ack_id"] != response["ack_id"]
    transport._receive_playback_ack(packet(response))
    assert not replacement.done()
    transport._receive_playback_ack(packet(new_response))
    assert await replacement is True


@pytest.mark.parametrize(
    "field",
    [
        "session_id",
        "turn_id",
        "output_generation",
        "assignment_generation",
        "connection_id",
        "participant_identity",
        "ack_id",
        "observation",
        "type",
    ],
)
async def test_every_scope_field_must_match(field):
    transport, sent = configured()
    task, response = await begin(transport, sent)
    transport._receive_playback_ack(packet({**response, field: "stale"}))
    assert not task.done()
    transport._receive_playback_ack(packet(response))
    assert await task is True


@pytest.mark.parametrize("bad", ["outsider", "topic", "server", "malformed", "large", "array"])
async def test_untrusted_packet_is_ignored(bad):
    transport, sent = configured()
    task, response = await begin(transport, sent)
    incoming = packet(response)
    if bad == "outsider":
        incoming.participant.identity = "intruder"
    elif bad == "topic":
        incoming.topic = "xymphony.runtime"
    elif bad == "server":
        incoming.participant = None
    elif bad == "malformed":
        incoming.data = b"\xffnot-json"
    elif bad == "large":
        incoming.data = b" " * 4097
    elif bad == "array":
        incoming.data = b"[]"
    transport._receive_playback_ack(incoming)
    assert not task.done()
    transport._receive_playback_ack(packet(response))
    assert await task is True


async def test_timeout_cancellation_and_absent_binding_fail_closed():
    transport, sent = configured()
    assert await transport.request_browser_playback_ack(SCOPE, timeout_seconds=0.001) is False
    assert transport._playback_ack is None
    task, _ = await begin(transport, sent)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert transport._playback_ack is None
    transport._expected_browser = None
    assert await transport.request_browser_playback_ack(SCOPE) is None
    transport._expected_browser = "owned-browser"
    assert await transport.request_browser_playback_ack({**SCOPE, "connection_id": "old"}) is False


@pytest.mark.parametrize("action", ["clear", "reconnect", "disconnect", "new_output"])
async def test_pending_ack_invalidated_by_output_or_connection_lifecycle(action):
    transport, sent = configured()
    task, response = await begin(transport, sent)
    if action == "clear":
        transport.clear_audio_output()
    elif action == "reconnect":
        await transport._set_state(TransportConnectionState.RECONNECTING)
    elif action == "disconnect":
        await transport._set_state(TransportConnectionState.DISCONNECTED)
    else:
        from tests.unit.realtime.test_output_activity import Source, output

        transport._audio_source = Source()
        await transport.publish_audio_output(output("new-turn"))
    transport._receive_playback_ack(packet(response))
    assert await task is False


async def test_room_handler_registration_and_bound_participant_leave():
    transport, sent = configured()
    handlers = {}

    def register(name):
        def decorate(callback):
            handlers[name] = callback
            return callback

        return decorate

    transport._room.on = register
    transport._register_room_handlers()
    task, response = await begin(transport, sent)
    handlers["data_received"](packet(response))
    assert await task is True
    task, _ = await begin(transport, sent)
    handlers["participant_disconnected"](SimpleNamespace(identity="owned-browser"))
    assert await task is False
    await asyncio.sleep(0)


async def test_clear_after_packet_before_waiter_resumes_cannot_confirm_old_output():
    transport, sent = configured()
    task, response = await begin(transport, sent)
    transport._receive_playback_ack(packet(response))
    transport.clear_audio_output()
    assert await task is False


async def test_replacement_request_invalidates_previous_token():
    transport, sent = configured()
    old, old_response = await begin(transport, sent)
    replacement, response = await begin(transport, sent)
    assert await old is False
    transport._receive_playback_ack(packet(old_response))
    assert not replacement.done()
    transport._receive_playback_ack(packet(response))
    assert await replacement is True


async def test_publish_failure_cleans_pending_request_and_sip_cannot_ack_browser():
    transport, sent = configured()

    async def fail(*args, **kwargs):
        raise ConnectionError("injected data publication failure")

    transport._room.local_participant.publish_data = fail
    with pytest.raises(ConnectionError):
        await transport.request_browser_playback_ack(SCOPE)
    assert transport._playback_ack is None
    transport._expected_sip = ("sip", "attempt")
    assert await transport.request_browser_playback_ack(SCOPE) is None
    assert not sent
