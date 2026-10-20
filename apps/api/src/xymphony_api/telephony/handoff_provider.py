"""Room-preserving operator SIP join. Disabled unless explicitly configured.

No blind retry after dispatch intent. Acknowledgement is distinct from a joined
operator. No SDK credentials, destinations or call identifiers enter public DTOs.
"""

import asyncio
from dataclasses import dataclass
from typing import Protocol

from livekit import api
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class HandoffSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="handoff_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    enabled: bool = False
    operators: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    wait_seconds: int = Field(default=300, ge=30, le=1800)
    join_seconds: int = Field(default=90, ge=30, le=180)
    escalation_duration_seconds: int | None = Field(default=None, ge=30, le=1800)
    tool_failure_threshold: int | None = Field(default=None, ge=2, le=20)

    def supports(self, owner: object) -> bool:
        import re

        destination = self.operators.get(str(owner))
        return bool(
            self.enabled
            and destination
            and re.fullmatch(r"\+[1-9][0-9]{7,14}", destination.get_secret_value())
        )


@dataclass(frozen=True)
class HandoffTarget:
    handoff_id: str
    room: str
    identity: str
    owner_id: str


@dataclass(frozen=True)
class HandoffObservation:
    state: str  # accepted / joined / missing / unknown
    provider_id: str | None = None


class HandoffProvider(Protocol):
    async def invite(self, target: HandoffTarget) -> HandoffObservation: ...
    async def observe(self, target: HandoffTarget) -> HandoffObservation: ...
    async def release(self, target: HandoffTarget) -> None: ...


class LiveKitHandoff:
    def __init__(self, client: api.LiveKitAPI, settings: HandoffSettings, trunk: str, caller: str):
        self.client, self.settings, self.trunk, self.caller = client, settings, trunk, caller

    async def invite(self, target: HandoffTarget) -> HandoffObservation:
        if not self.settings.supports(target.owner_id) or not self.trunk or not self.caller:
            raise ValueError("handoff_configuration_unavailable")
        async with asyncio.timeout(20):
            response = await self.client.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    sip_trunk_id=self.trunk,
                    sip_number=self.caller,
                    sip_call_to=self.settings.operators[target.owner_id].get_secret_value(),
                    room_name=target.room,
                    participant_identity=target.identity,
                    participant_name="Claim supervisor",
                    hide_phone_number=True,
                    participant_attributes={"xymphony.handoff": target.handoff_id},
                    wait_until_answered=False,
                )
            )
        return HandoffObservation("accepted", response.sip_call_id)

    async def observe(self, target: HandoffTarget) -> HandoffObservation:
        try:
            async with asyncio.timeout(15):
                participant = await self.client.room.get_participant(
                    api.RoomParticipantIdentity(room=target.room, identity=target.identity)
                )
        except api.TwirpError as exc:
            if exc.code == "not_found":
                return HandoffObservation("missing")
            raise
        attrs = participant.attributes
        if (
            participant.identity != target.identity
            or participant.kind != api.ParticipantInfo.SIP
            or attrs.get("xymphony.handoff") != target.handoff_id
            or not attrs.get("sip.callID")
        ):
            return HandoffObservation("unknown")
        return HandoffObservation(
            "joined" if attrs.get("sip.callStatus") == "active" else "accepted", attrs["sip.callID"]
        )

    async def release(self, target: HandoffTarget) -> None:
        try:
            async with asyncio.timeout(15):
                await self.client.room.remove_participant(
                    api.RoomParticipantIdentity(room=target.room, identity=target.identity)
                )
        except api.TwirpError as exc:
            if exc.code != "not_found":
                raise
