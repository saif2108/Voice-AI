"""LiveKit SIP adapter. One SDK invocation per durable dispatch intent."""

import asyncio

import aiohttp
from google.protobuf.duration_pb2 import Duration
from livekit import api

from xymphony_realtime.telephony import CallObservation, DialFailure, DialTarget


def observe_participant(participant: api.ParticipantInfo, target: DialTarget) -> CallObservation:
    attrs = participant.attributes
    if (
        participant.identity != target.participant
        or participant.kind != api.ParticipantInfo.SIP
        or attrs.get("xymphony.call_attempt") != target.attempt_id
        or not attrs.get("sip.callID")
    ):
        return CallObservation("invalid")
    state = {"active": "connected", "dialing": "dialing", "hangup": "ended"}.get(
        attrs.get("sip.callStatus", ""), "unknown"
    )
    return CallObservation(
        state,
        participant.sid,
        attrs.get("sip.callID"),
        attrs.get("sip.callIDFull"),
        attrs.get("sip.twilio.callSid"),
    )


class LiveKitSIPProvider:
    def __init__(
        self,
        client: api.LiveKitAPI,
        *,
        trunk_id: str,
        caller_id: str,
        ring_seconds: int,
        max_duration_seconds: int,
    ) -> None:
        self.client, self.trunk_id, self.caller_id = client, trunk_id, caller_id
        self.ring_seconds, self.max_duration_seconds = ring_seconds, max_duration_seconds

    async def initiate_call(self, target: DialTarget) -> CallObservation:
        if not self.trunk_id or not self.caller_id:
            raise DialFailure("sip_configuration_missing", "failed")
        try:
            result = await self.client.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    sip_trunk_id=self.trunk_id,
                    sip_number=self.caller_id,
                    sip_call_to=target.destination,
                    room_name=target.room,
                    participant_identity=target.participant,
                    participant_name="Claim customer",
                    participant_attributes={"xymphony.call_attempt": target.attempt_id},
                    hide_phone_number=True,
                    wait_until_answered=True,
                    ringing_timeout=Duration(seconds=self.ring_seconds),
                    max_call_duration=Duration(seconds=self.max_duration_seconds),
                )
            )
            # wait_until_answered is provider evidence; later authenticated polling
            # additionally verifies the SIP participant attributes before accepting audio.
            return CallObservation("connected", result.participant_id, result.sip_call_id)
        except api.SipCallError as exc:
            status = exc.sip_status_code
            outcome = "busy" if status == 486 else "no_answer" if status in {408, 480} else "failed"
            raise DialFailure("sip_" + str(status or "failed"), outcome) from None
        except api.TwirpError as exc:
            known = exc.code in {
                "invalid_argument",
                "unauthenticated",
                "permission_denied",
                "not_found",
                "failed_precondition",
                "resource_exhausted",
            }
            raise DialFailure(
                "sip_request_rejected" if known else "sip_outcome_unknown",
                "failed" if known else "uncertain",
            ) from None
        except (TimeoutError, asyncio.CancelledError, aiohttp.ClientError):
            raise DialFailure("sip_transport_unknown") from None

    async def get_call_status(self, target: DialTarget) -> CallObservation:
        try:
            participant = await self.client.room.get_participant(
                api.RoomParticipantIdentity(
                    room=target.room,
                    identity=target.participant,
                )
            )
            return observe_participant(participant, target)
        except api.TwirpError as exc:
            if exc.code == "not_found":
                return CallObservation("missing")
            raise DialFailure("sip_observation_unavailable") from None
        except (TimeoutError, aiohttp.ClientError):
            raise DialFailure("sip_observation_unavailable") from None

    async def terminate_call(self, target: DialTarget) -> None:
        # Dedicated, server-generated room. Deletion also closes a late SIP leg
        # already present; uncertain in-flight creates still require reconciliation.
        try:
            await self.client.room.delete_room(api.DeleteRoomRequest(room=target.room))
        except api.TwirpError as exc:
            if exc.code != "not_found":
                raise DialFailure("sip_termination_unknown") from None
        except (TimeoutError, aiohttp.ClientError):
            raise DialFailure("sip_termination_unknown") from None
