"""Private bounded storage and optional LiveKit egress. No test adapter in production."""

import asyncio
import hashlib
import io
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MediaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="claim_media_", extra="ignore")
    enabled: bool = False
    # Private directory shared with egress, provisioned by the operator, never public/.
    root: Path | None = None
    egress_root: str | None = None
    retention_days: int = Field(default=30, ge=1, le=365)
    max_bytes: int = Field(default=64 * 1024 * 1024, ge=1024, le=128 * 1024 * 1024)


@dataclass(frozen=True)
class RecordingObservation:
    state: Literal["recording", "processing", "available", "failed", "unavailable"]
    provider_id: str | None = None


class RecordingProvider(Protocol):
    name: str

    def observe(self, room: str, key: str, provider_id: str | None) -> RecordingObservation: ...
    def start(self, room: str, key: str) -> RecordingObservation: ...
    def stop(self, provider_id: str) -> None: ...


class PrivateRecordings:
    def __init__(self, settings: MediaSettings):
        self.settings = settings

    def path(self, key: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}\.ogg", key) or self.settings.root is None:
            raise ValueError("Invalid private recording location")
        root = self.settings.root
        if not root.is_absolute() or not root.is_dir():
            raise ValueError("Private recording directory is unavailable")
        # Reject symlinks/junctions in every component, including Windows reparse points.
        for part in (root, *root.parents, root / key):
            if part.is_symlink() or (
                part.exists() and getattr(part, "is_junction", lambda: False)()
            ):
                raise ValueError("Unsafe private recording path")
        target = root / key
        if target.resolve().parent != root.resolve():
            raise ValueError("Unsafe private recording path")
        return target

    def read(self, key: str) -> tuple[bytes, str, str]:
        path = self.path(key)
        if path.stat().st_size > self.settings.max_bytes:
            raise ValueError("Recording exceeds configured bound")
        with path.open("rb") as source:
            data = source.read(self.settings.max_bytes + 1)
        if not data or len(data) > self.settings.max_bytes:
            raise ValueError("Invalid recording size")
        if data.startswith(b"OggS") and (b"OpusHead" in data[:256] or b"vorbis" in data[:256]):
            media = "audio/ogg"
        elif data.startswith(b"RIFF"):
            # Deterministic adapters can return real PCM WAV; never arbitrary executable data.
            with wave.open(io.BytesIO(data)) as audio:
                if audio.getnframes() == 0 or audio.getnchannels() not in (1, 2):
                    raise ValueError("Invalid recording audio")
                expected = audio.getnframes() * audio.getnchannels() * audio.getsampwidth()
                if len(audio.readframes(audio.getnframes())) != expected:
                    raise ValueError("Truncated recording")
            media = "audio/wav"
        else:
            raise ValueError("Unsupported recording audio")
        return data, media, hashlib.sha256(data).hexdigest()

    def delete(self, key: str) -> None:
        self.path(key).unlink(missing_ok=True)


class LiveKitRecording:
    """Opt-in self-hosted egress to a shared private filesystem (not cloud URLs).

    A persisted start intent precedes StartRoomCompositeEgress. Recovery only
    observes that intent; it never blindly starts a second egress after a timeout.
    """

    name = "livekit_egress"

    def __init__(self, settings: MediaSettings):
        self.settings = settings

    async def _request(
        self, action: str, room: str = "", key: str = "", identifier: str = ""
    ) -> RecordingObservation:
        from livekit import api

        from xymphony_api.config import get_settings

        base = get_settings()
        async with api.LiveKitAPI(
            base.livekit_url, base.livekit_api_key, base.livekit_api_secret
        ) as client:
            async with asyncio.timeout(15):
                if action == "start":
                    if not self.settings.egress_root:
                        return RecordingObservation("unavailable")
                    info = await client.egress.start_room_composite_egress(
                        api.RoomCompositeEgressRequest(
                            room_name=room,
                            audio_only=True,
                            file_outputs=[
                                api.EncodedFileOutput(
                                    file_type=api.OGG,
                                    filepath=self.settings.egress_root.rstrip("/") + "/" + key,
                                    disable_manifest=True,
                                )
                            ],
                        )
                    )
                elif action == "stop":
                    info = await client.egress.stop_egress(
                        api.StopEgressRequest(egress_id=identifier)
                    )
                else:
                    result = await client.egress.list_egress(
                        api.ListEgressRequest(room_name=room, egress_id=identifier)
                    )
                    matches = [
                        e
                        for e in result.items
                        if e.room_name == room
                        and (
                            (identifier and e.egress_id == identifier)
                            or (
                                not identifier
                                and any(
                                    f.filepath.endswith("/" + key)
                                    for f in e.room_composite.file_outputs
                                )
                            )
                        )
                    ]
                    if len(matches) != 1:
                        return RecordingObservation("unavailable")
                    info = matches[0]
                states = {
                    api.EGRESS_STARTING: "processing",
                    api.EGRESS_ACTIVE: "recording",
                    api.EGRESS_ENDING: "processing",
                    api.EGRESS_COMPLETE: "available",
                }
                state = states.get(info.status, "failed")
                return RecordingObservation(state, info.egress_id)  # type: ignore[arg-type]

    def observe(self, room: str, key: str, provider_id: str | None) -> RecordingObservation:
        return asyncio.run(self._request("observe", room, key, provider_id or ""))

    def start(self, room: str, key: str) -> RecordingObservation:
        return asyncio.run(self._request("start", room, key))

    def stop(self, provider_id: str) -> None:
        asyncio.run(self._request("stop", identifier=provider_id))


def configured_provider(settings: MediaSettings) -> RecordingProvider | None:
    from xymphony_api.config import get_settings

    if settings.root and settings.egress_root and get_settings().livekit_configured:
        return LiveKitRecording(settings)
    return None
