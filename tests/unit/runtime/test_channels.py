import asyncio

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config, make_bridge
from tests.unit.runtime.pipeline_helpers import make_pipeline_runtime

from xymphony_contracts.enums import Channel, EventType, Modality
from xymphony_runtime.channels import (
    LiveKitVoiceChannelAdapter,
    TextChannelAdapter,
    create_channel_adapter,
)
from xymphony_runtime.errors import InvalidRuntimeInputError


@pytest.mark.asyncio
async def test_text_adapter_routes_input_and_preserves_runtime_events() -> None:
    runtime = make_pipeline_runtime(llm_chunks=["Real response"])
    adapter = TextChannelAdapter(runtime)
    assert adapter.surface == Channel.PLAYGROUND
    assert adapter.modality == Modality.TEXT
    await adapter.send("hello")
    assert any(event.type == EventType.LLM_RESPONSE for event in runtime.admitted_events)
    assert len(runtime.turns) == 1
    with pytest.raises(InvalidRuntimeInputError):
        await adapter.send(" ")
    await adapter.disconnect()
    assert not runtime.running


@pytest.mark.asyncio
async def test_voice_adapter_reuses_bridge_transport_lifecycle() -> None:
    bridge = make_bridge()
    adapter = LiveKitVoiceChannelAdapter(bridge)
    assert adapter.surface == Channel.PLAYGROUND
    assert adapter.modality == Modality.AUDIO
    task = asyncio.create_task(adapter.run(bridge_transport_config()))
    for _ in range(20):
        if bridge.transport.connect_calls:
            break
        await asyncio.sleep(0)
    await adapter.disconnect()
    await task
    assert bridge.transport.connect_calls == 1
    assert bridge.transport.disconnect_calls == 1
    assert not bridge.runtime.running


def test_factory_rejects_modality_mismatch() -> None:
    runtime = make_pipeline_runtime()
    bridge = make_bridge()
    assert isinstance(create_channel_adapter(modality=Modality.TEXT, runtime=runtime),
                      TextChannelAdapter)
    assert isinstance(create_channel_adapter(modality=Modality.AUDIO, bridge=bridge),
                      LiveKitVoiceChannelAdapter)
    with pytest.raises(ValueError):
        create_channel_adapter(modality=Modality.AUDIO, runtime=runtime)
