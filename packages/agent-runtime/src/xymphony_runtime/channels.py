"""Channel lifecycle adapters around the same AgentRuntime execution core."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from xymphony_contracts.enums import Channel, Modality
from xymphony_contracts.media_transport import MediaTransportConfig
from xymphony_runtime.bridge import RuntimeMediaBridge
from xymphony_runtime.input import RuntimeInput
from xymphony_runtime.runtime import AgentRuntime
from xymphony_runtime.worker import RuntimeWorkerSession


class ChannelAdapter(Protocol):
    @property
    def surface(self) -> Channel: ...

    @property
    def modality(self) -> Modality: ...

    async def cancel(self, turn_id: UUID | None = None) -> None: ...

    async def disconnect(self) -> None: ...


class TextChannelAdapter:
    """HTTP/text input adapter; the API continues to enforce authentication."""

    def __init__(self, runtime: AgentRuntime) -> None:
        self.runtime = runtime

    @property
    def surface(self) -> Channel:
        return self.runtime.context.channel

    @property
    def modality(self) -> Modality:
        return Modality.TEXT

    async def send(self, content: str) -> None:
        if not self.runtime.running:
            await self.runtime.start()
        await self.runtime.handle_input(RuntimeInput.text_input(content))

    async def cancel(self, turn_id: UUID | None = None) -> None:
        if self.runtime.running:
            await self.runtime.handle_input(RuntimeInput.cancel_turn(turn_id))

    async def disconnect(self) -> None:
        if self.runtime.running:
            await self.runtime.stop(reason="connection_detached")


class LiveKitVoiceChannelAdapter:
    """Voice connection adapter; RuntimeMediaBridge owns VAD/STT/TTS mapping."""

    def __init__(self, bridge: RuntimeMediaBridge) -> None:
        self.bridge = bridge
        self.worker = RuntimeWorkerSession(bridge)

    @property
    def surface(self) -> Channel:
        return self.bridge.runtime.context.channel

    @property
    def modality(self) -> Modality:
        return Modality.AUDIO

    async def run(self, config: MediaTransportConfig) -> None:
        await self.worker.run(config)

    async def shutdown(self) -> None:
        await self.worker.shutdown()

    async def cancel(self, turn_id: UUID | None = None) -> None:
        if self.bridge.runtime.running:
            await self.bridge.handle_input(RuntimeInput.cancel_turn(turn_id))

    async def disconnect(self) -> None:
        await self.shutdown()


def create_channel_adapter(
    *, modality: Modality, runtime: AgentRuntime | None = None,
    bridge: RuntimeMediaBridge | None = None,
) -> ChannelAdapter:
    if modality == Modality.TEXT and runtime is not None and bridge is None:
        return TextChannelAdapter(runtime)
    if modality == Modality.AUDIO and bridge is not None and runtime is None:
        return LiveKitVoiceChannelAdapter(bridge)
    raise ValueError("Channel modality requires exactly the matching runtime or media bridge")
