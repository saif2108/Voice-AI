"""Installed SIP SDK contract and media gate; every network method is mocked."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from livekit import api, rtc

from xymphony_realtime.livekit_sip import LiveKitSIPProvider, observe_participant
from xymphony_realtime.livekit_transport import LiveKitMediaTransport
from xymphony_realtime.telephony import DialFailure, DialTarget

TARGET = DialTarget("attempt1", "private-room", "callee-attempt1", "+14155550128")


def provider(error=None):
    client = SimpleNamespace(
        sip=SimpleNamespace(
            create_sip_participant=AsyncMock(
                return_value=api.SIPParticipantInfo(
                    participant_id="PA_test", sip_call_id="SIP_test"
                ),
                side_effect=error,
            )
        ),
        room=SimpleNamespace(get_participant=AsyncMock(), delete_room=AsyncMock()),
    )
    return LiveKitSIPProvider(
        client,
        trunk_id="ST_test",
        caller_id="+14155550129",
        ring_seconds=30,
        max_duration_seconds=300,
    ), client


@pytest.mark.asyncio
async def test_exact_sdk_request_and_response():
    adapter, client = provider()
    result = await adapter.initiate_call(TARGET)
    request = client.sip.create_sip_participant.call_args.args[0]
    assert request.wait_until_answered and request.hide_phone_number
    assert request.participant_identity == TARGET.participant
    assert request.room_name == TARGET.room
    assert request.participant_attributes["xymphony.call_attempt"] == TARGET.attempt_id
    assert request.max_call_duration.seconds == 300 and request.ringing_timeout.seconds == 30
    assert result.state == "connected" and result.call_id == "SIP_test"


@pytest.mark.parametrize(
    ("status", "expected"),
    [(486, "busy"), (408, "no_answer"), (480, "no_answer"), (603, "failed"), (503, "failed")],
)
@pytest.mark.asyncio
async def test_observed_sip_failure_classification(status, expected):
    adapter, _ = provider(
        api.SipCallError(
            "unavailable",
            "private provider message",
            status=500,
            metadata={"sip_status_code": str(status)},
        )
    )
    with pytest.raises(DialFailure) as raised:
        await adapter.initiate_call(TARGET)
    assert raised.value.outcome == expected
    assert "private" not in str(raised.value)


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("unauthenticated", "failed"),
        ("permission_denied", "failed"),
        ("resource_exhausted", "failed"),
        ("unavailable", "uncertain"),
    ],
)
@pytest.mark.asyncio
async def test_generic_failures_are_sanitized(code, expected):
    adapter, _ = provider(api.TwirpError(code, "secret provider detail", status=500))
    with pytest.raises(DialFailure) as raised:
        await adapter.initiate_call(TARGET)
    assert raised.value.outcome == expected and "secret" not in str(raised.value)


@pytest.mark.asyncio
async def test_timeout_is_uncertain_and_missing_is_not_proof_of_no_call():
    adapter, client = provider(TimeoutError())
    with pytest.raises(DialFailure) as raised:
        await adapter.initiate_call(TARGET)
    assert raised.value.outcome == "uncertain"
    client.room.get_participant.side_effect = api.TwirpError("not_found", "missing", status=404)
    assert (await adapter.get_call_status(TARGET)).state == "missing"
    client.room.delete_room.side_effect = api.TwirpError("not_found", "missing", status=404)
    await adapter.terminate_call(TARGET)


@pytest.mark.parametrize("wrong", ["identity", "kind", "attempt", "call_id", "inactive", "none"])
@pytest.mark.asyncio
async def test_media_gate_rejects_unrelated_and_old_attempts(wrong):
    transport = LiveKitMediaTransport()
    transport.require_sip_participant(TARGET.participant, TARGET.attempt_id)
    attrs = {
        "xymphony.call_attempt": TARGET.attempt_id,
        "sip.callID": "SIP_test",
        "sip.callStatus": "active",
    }
    participant = SimpleNamespace(
        identity=TARGET.participant, kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP, attributes=attrs
    )
    if wrong == "identity":
        participant.identity = "other"
    if wrong == "kind":
        participant.kind = rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD
    if wrong == "attempt":
        attrs["xymphony.call_attempt"] = "old-attempt"
    if wrong == "call_id":
        attrs.pop("sip.callID")
    if wrong == "inactive":
        attrs["sip.callStatus"] = "dialing"
    assert transport.accepts_participant(participant) == (wrong == "none")


def test_sip_observation_requires_identity_kind_and_correlation():
    p = api.ParticipantInfo(
        identity=TARGET.participant,
        kind=api.ParticipantInfo.SIP,
        attributes={
            "sip.callID": "SIP_test",
            "sip.callStatus": "active",
            "xymphony.call_attempt": TARGET.attempt_id,
        },
    )
    assert observe_participant(p, TARGET).state == "connected"
    p.attributes["xymphony.call_attempt"] = "previous"
    assert observe_participant(p, TARGET).state == "invalid"


@pytest.mark.asyncio
@pytest.mark.parametrize("output_fails", [False, True])
async def test_readiness_only_after_outgoing_audio_ready(output_fails):
    from tests.unit.runtime.bridge_helpers import bridge_transport_config

    transport = LiveKitMediaTransport()
    stages = []
    transport._room = SimpleNamespace(connect=AsyncMock(), remote_participants={})
    transport._register_room_handlers = lambda: None

    async def output(config):
        stages.append("output")
        if output_fails:
            raise RuntimeError("track failed")

    async def ready():
        stages.append("ready")

    transport._setup_outgoing_audio = output
    transport.on_media_ready(ready)
    if output_fails:
        with pytest.raises(RuntimeError, match="track failed"):
            await transport.connect(bridge_transport_config())
        assert stages == ["output"]
    else:
        await transport.connect(bridge_transport_config())
        assert stages == ["output", "ready"]
