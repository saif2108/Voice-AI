"""Real SQL/admission/worker bootstrap with deterministic network audio and transport.

This verifies the production bridge and persistence boundaries without spending
provider credits. It is not evidence of physical microphone or real STT accuracy.
"""

import asyncio
from uuid import UUID

import pytest
from sqlalchemy import func, select

from tests.integration.test_text_turn import _agent_version, _create_session, _publish
from tests.unit.runtime.bridge_helpers import bridge_transport_config
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import ConversationMessageRow, TurnReceiptRow
from xymphony_providers.elevenlabs_tts import ElevenLabsTTSProvider
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import RuntimeInput
from xymphony_runtime_worker.bootstrap import build_voice_worker_from_db


@pytest.mark.asyncio
async def test_burst_network_pcm_persists_repeated_voice_exchanges(client, project_id):
    agent, version = _agent_version(client, project_id)
    _publish(client, project_id, agent, version)
    session = UUID(_create_session(client, project_id, agent, version))
    factory = get_session_factory(get_settings())
    network_chunks = [bytes(640) for _ in range(300)] + [bytes(96001), bytes(1)]
    expected = b"".join(network_chunks)
    tts = ElevenLabsTTSProvider(
        api_key="isolated-test-key",
        default_voice_ref="test-voice",
        stream_factory=lambda *_args: iter(network_chunks),
    )

    class SlowTransport(FakeMediaTransport):
        async def publish_audio_output(self, frame):
            await asyncio.sleep(0)
            await super().publish_audio_output(frame)

    transport = SlowTransport()
    with factory() as sql:
        components = build_voice_worker_from_db(
            sql,
            session,
            transport=transport,
            llm_provider=FakeLLMProvider(chunks=["A deterministic spoken response"]),
            stt_provider=FakeSTTProvider(),
            tts_provider=tts,
        )
        sql.commit()
    run = asyncio.create_task(components.bridge.run(bridge_transport_config()))
    await asyncio.sleep(0)
    try:
        for number in range(8):
            start = len(transport.published_output_frames)
            await components.bridge.handle_input(RuntimeInput.text_input(f"Question {number}"))
            frames = transport.published_output_frames[start:]
            assert b"".join(frame.data for frame in frames) == expected
            assert all(len(frame.data) <= 32000 and len(frame.data) % 2 == 0 for frame in frames)
            assert not tts._chunk_audio, "Consumed PCM must not accumulate in the provider cache"
            with factory() as sql:
                assert (
                    sql.scalar(
                        select(func.count())
                        .select_from(ConversationMessageRow)
                        .where(
                            ConversationMessageRow.session_id == session,
                        )
                    )
                    == (number + 1) * 2
                )
                assert (
                    sql.scalar(
                        select(func.count())
                        .select_from(TurnReceiptRow)
                        .where(
                            TurnReceiptRow.session_id == session,
                            TurnReceiptRow.status == "completed",
                        )
                    )
                    == number + 1
                )
    finally:
        await components.bridge.shutdown()
        await run
        await components.runtime.aclose()
