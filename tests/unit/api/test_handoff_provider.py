"""Exercise installed SDK request shapes without a LiveKit server or SIP call."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from livekit import api

from xymphony_api.telephony.handoff_provider import (
    HandoffSettings,
    HandoffTarget,
    LiveKitHandoff,
)


@pytest.mark.asyncio
async def test_room_preserving_invite_and_authoritative_operator_observation():
    target = HandoffTarget("handoff-1", "existing-customer-room", "approved-operator", "staff-1")
    settings = HandoffSettings(_env_file=None, enabled=True, operators={"staff-1": "+14155550129"})
    sip = SimpleNamespace(
        create_sip_participant=AsyncMock(
            return_value=api.SIPParticipantInfo(sip_call_id="actual-sdk-call-id")
        )
    )
    room = SimpleNamespace(
        get_participant=AsyncMock(
            return_value=api.ParticipantInfo(
                identity=target.identity,
                kind=api.ParticipantInfo.SIP,
                attributes={
                    "xymphony.handoff": target.handoff_id,
                    "sip.callID": "actual-sdk-call-id",
                    "sip.callStatus": "active",
                },
            )
        ),
        remove_participant=AsyncMock(),
    )
    provider = LiveKitHandoff(
        SimpleNamespace(sip=sip, room=room), settings, "approved-trunk", "+14155550127"
    )
    assert (await provider.invite(target)).state == "accepted"
    request = sip.create_sip_participant.call_args.args[0]
    assert request.room_name == "existing-customer-room" and request.hide_phone_number
    assert request.participant_attributes["xymphony.handoff"] == "handoff-1"
    assert not request.wait_until_answered
    assert (await provider.observe(target)).state == "joined"
    await provider.release(target)
    assert room.remove_participant.call_args.args[0].identity == "approved-operator"
    # The customer participant/room is not removed by release.
    room.get_participant.return_value.attributes["xymphony.handoff"] = "wrong-attempt"
    assert (await provider.observe(target)).state == "unknown"


@pytest.mark.asyncio
async def test_disabled_handoff_cannot_invite_and_absence_is_not_joined():
    settings = HandoffSettings(_env_file=None)
    room = SimpleNamespace(
        get_participant=AsyncMock(side_effect=api.TwirpError("not_found", "private", status=404))
    )
    sip = SimpleNamespace(create_sip_participant=AsyncMock())
    provider = LiveKitHandoff(SimpleNamespace(room=room, sip=sip), settings, "", "")
    target = HandoffTarget("h", "r", "i", "u")
    with pytest.raises(ValueError):
        await provider.invite(target)
    sip.create_sip_participant.assert_not_awaited()
    assert (await provider.observe(target)).state == "missing"
