"""Browser observations stay separate from worker queue/receipt semantics."""

import asyncio

import pytest
from tests.unit.runtime.bridge_helpers import bridge_transport_config, make_bridge
from tests.unit.runtime.voice_helpers import make_voice_runtime

from xymphony_providers.fake_tts import FakeTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import RuntimeInput


class ObservationTransport(FakeMediaTransport):
    def __init__(self):
        super().__init__()
        self.events = []
        self.requested = asyncio.Event()
        self.answer = asyncio.Future()
        self.scope = None

    async def wait_for_audio_playout(self):
        pass

    async def publish_runtime_event(self, payload):
        self.events.append(payload)

    async def request_browser_playback_ack(self, scope):
        self.scope = scope
        self.requested.set()
        return await self.answer


async def running():
    transport = ObservationTransport()
    runtime = make_voice_runtime(
        tts_provider=FakeTTSProvider(chunks=["out"], chunk_audio={"out": bytes(640)}),
        llm_chunks=["answer"],
    )
    bridge = make_bridge(runtime=runtime, transport=transport)
    run = asyncio.create_task(bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    await bridge.handle_input(RuntimeInput.text_input("hello"))
    await asyncio.wait_for(transport.requested.wait(), 1)
    return bridge, transport, run


@pytest.mark.parametrize("result", [True, False, None])
async def test_browser_evidence_does_not_upgrade_or_block_receipts(result):
    bridge, transport, run = await running()
    try:
        turn = bridge.runtime.turns[-1]
        assert turn.state.is_terminal  # Browser evidence did not delay completion.
        assert bridge.runtime.delivery_status(turn.id) == "local_playout_completed"
        worker = [event for event in transport.events if event["type"] == "WorkerAudioQueueDrained"]
        assert len(worker) == 1
        assert not any(event["type"] == "AudioPlayoutComplete" for event in transport.events)
        assert transport.scope == {key: value for key, value in worker[0].items() if key != "type"}
        transport.answer.set_result(result)
        await asyncio.sleep(0.15)
        browser = [
            event for event in transport.events if event["type"].startswith("BrowserPlayback")
        ]
        if result is None:
            assert not browser
        else:
            assert len(browser) == 1
            assert browser[0]["type"] == (
                "BrowserPlaybackAcknowledged" if result else "BrowserPlaybackUnconfirmed"
            )
            assert browser[0]["observation"] == (
                "audio_element_playing" if result else "unconfirmed"
            )
        assert bridge.runtime.delivery_status(turn.id) == "local_playout_completed"
    finally:
        await bridge.shutdown()
        await run


@pytest.mark.parametrize("fence", ["shutdown", "superseded", "assignment", "owner", "interrupted"])
async def test_stale_or_unowned_browser_evidence_is_suppressed(fence):
    bridge, transport, run = await running()
    try:
        if fence == "shutdown":
            bridge._shutdown.set()
        elif fence == "superseded":
            bridge._playback_observation_turn_id = None
        elif fence == "assignment":
            bridge.runtime.context.assignment_generation = 12
        elif fence == "interrupted":
            bridge.runtime.context.cancel_turn(bridge.runtime.turns[-1].id)
        else:

            async def denied():
                raise RuntimeError("injected owner fence")

            bridge.runtime.assert_audio_owner = denied
        transport.answer.set_result(True)
        await asyncio.sleep(0.15)
        assert not any(event["type"].startswith("BrowserPlayback") for event in transport.events)
    finally:
        await bridge.shutdown()
        await run
