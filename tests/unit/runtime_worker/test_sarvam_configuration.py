"""Pinned version selection and offline audio transport regression coverage."""

import asyncio
from datetime import UTC, datetime
from unittest.mock import Mock

import httpx
import pytest
from pydantic import ValidationError
from tests.helpers import make_agent_version, tts_binding
from tests.unit.providers.test_sarvam_tts import PCM
from tests.unit.runtime.bridge_helpers import bridge_transport_config
from tests.unit.runtime_worker.test_voice_worker_integration import _seed_repos

from xymphony_api.config import Settings
from xymphony_api.provider_admission import ProviderAdmission, admitted
from xymphony_contracts import AgentVersion, EventType
from xymphony_contracts.sarvam import V3_SPEAKERS, V4_SPEAKERS
from xymphony_providers.elevenlabs_tts import ElevenLabsTTSProvider
from xymphony_providers.fake_llm import FakeLLMProvider
from xymphony_providers.fake_stt import FakeSTTProvider
from xymphony_providers.registry import create_tts_provider
from xymphony_providers.sarvam_tts import SarvamTTSProvider
from xymphony_realtime import FakeMediaTransport
from xymphony_runtime import RuntimeInput
from xymphony_runtime_worker.bootstrap import (
    build_voice_worker,
    create_providers_from_version,
    runtime_configs_from_version,
)


@pytest.mark.parametrize(
    ("model", "speaker", "locale"),
    [
        ("bulbul:v4-flash", "simran_en_customer", "en"),
        ("bulbul:v4-flash", "ishita_hi_devotional", "hi"),
        ("bulbul:v3", "shubh", "ml"),
    ],
)
def test_published_snapshot_roundtrip_pins_model_voice_and_language(model, speaker, locale):
    version = make_agent_version(
        locale=locale,
        tts=tts_binding(
            provider_key="sarvam", voice_ref=speaker, params={"model_id": model, "speed": 0.95}
        ),
    )
    published = AgentVersion.model_validate(
        version.model_dump() | {"status": "published", "published_at": datetime.now(UTC)}
    )
    restored = AgentVersion.model_validate_json(published.model_dump_json())
    assert restored.tts == version.tts and restored.config_hash == version.config_hash
    config = runtime_configs_from_version(restored)[2]
    assert config.provider_key == "sarvam" and config.voice_ref == speaker
    assert config.params == {"model_id": model, "speed": 0.95, "language_code": locale + "-IN"}


@pytest.mark.parametrize(
    "changes",
    [
        {"voice_ref": "voice_default"},
        {"voice_ref": "shubh"},
        {"params": {"model_id": "eleven_flash_v2"}},
        {"params": {"language_code": "fr-FR"}},
        {"params": {"api-subscription-key": "synthetic-secret"}},
    ],
)
def test_invalid_provider_bindings_rejected(changes):
    with pytest.raises(ValidationError):
        tts_binding(**({"provider_key": "sarvam", "voice_ref": "simran_en_customer"} | changes))


def test_catalog_and_legacy_defaults():
    assert len(V4_SPEAKERS) == 222 and not V4_SPEAKERS.intersection(V3_SPEAKERS)
    legacy = make_agent_version()
    assert legacy.tts.provider_key == "elevenlabs"
    assert runtime_configs_from_version(legacy)[2].params["language_code"] == "en"
    with pytest.raises(ValidationError):
        tts_binding(params={"model_id": "bulbul:v4-flash"})
    with pytest.raises(ValidationError):
        make_agent_version(
            locale="fr", tts=tts_binding(provider_key="sarvam", voice_ref="simran_en_customer")
        )


@pytest.mark.parametrize(
    ("key", "cls", "speaker"),
    [
        ("sarvam", SarvamTTSProvider, "simran_en_customer"),
        ("elevenlabs", ElevenLabsTTSProvider, "voice_default"),
    ],
)
def test_worker_registry_selection_and_admission(monkeypatch, key, cls, speaker):
    monkeypatch.setenv(key.upper() + "_API_KEY", "synthetic")
    version = make_agent_version(tts=tts_binding(provider_key=key, voice_ref=speaker))
    monkeypatch.setattr("xymphony_api.provider_admission.get_session_factory", lambda _: Mock())
    provider = create_tts_provider(key, voice_ref=speaker)
    assert isinstance(provider, cls)
    wrapped = admitted(provider)
    assert isinstance(wrapped, ProviderAdmission) and wrapped.provider is provider
    _, _, resolved = create_providers_from_version(
        version, llm_provider=FakeLLMProvider(), stt_provider=FakeSTTProvider()
    )
    assert isinstance(resolved.provider, cls)


@pytest.mark.parametrize("failure", [False, True])
async def test_sarvam_audio_reaches_existing_bridge_without_replay(monkeypatch, failure):
    monkeypatch.setattr("xymphony_api.provider_admission.admitted", lambda provider: provider)
    seen = []

    def handler(req):
        seen.append(req)
        return (
            httpx.Response(503, text="private")
            if failure
            else httpx.Response(200, content=PCM, headers={"content-type": "audio/pcm"})
        )

    provider = SarvamTTSProvider(api_key="synthetic", transport=httpx.MockTransport(handler))
    sessions, conversation, session = _seed_repos()
    version = make_agent_version(
        tts=tts_binding(provider_key="sarvam", voice_ref="simran_en_customer")
    )
    components = build_voice_worker(
        session=session,
        agent_version=version,
        session_repository=sessions,
        conversation_repository=conversation,
        transport=FakeMediaTransport(),
        llm_provider=FakeLLMProvider(chunks=["Synthetic answer."]),
        stt_provider=FakeSTTProvider(),
        tts_provider=provider,
    )
    task = asyncio.create_task(components.bridge.run(bridge_transport_config()))
    try:
        async with asyncio.timeout(2):
            while not components.runtime.running:
                await asyncio.sleep(0)
            await components.runtime.handle_input(RuntimeInput.text_input("Synthetic input."))
        frames = components.bridge.published_output_frames
        if failure:
            assert not frames
            assert any(
                event.type == EventType.ERROR for event in components.runtime.admitted_events
            )
        else:
            assert b"".join(frame.data for frame in frames) == PCM
            assert all(frame.sample_rate_hz == 16000 and frame.channels == 1 for frame in frames)
        assert len(seen) == 1
    finally:
        await components.bridge.shutdown()
        await task


def test_sarvam_secret_is_not_in_settings_repr():
    settings = Settings(_env_file=None, sarvam_api_key="synthetic-hidden-key", voice_enabled=False)
    assert "synthetic-hidden-key" not in repr(settings)


@pytest.mark.parametrize("provider", ["sarvam", "elevenlabs", None])
def test_production_voice_accepts_either_tts_credential_and_requires_one(provider):
    values = dict(
        _env_file=None,
        xymphony_env="production",
        database_url="postgresql+psycopg://localhost/synthetic",
        auth_jwt_secret="synthetic-signing-key-which-is-long-enough",
        cors_origins=["https://synthetic.test"],
        enabled_llm_providers=[],
        livekit_url="wss://synthetic.test",
        livekit_api_key="synthetic",
        livekit_api_secret="synthetic",
        assemblyai_api_key="synthetic",
        elevenlabs_api_key="synthetic" if provider == "elevenlabs" else None,
        sarvam_api_key="synthetic" if provider == "sarvam" else None,
        voice_enabled=True,
    )
    if provider is None:
        with pytest.raises(ValidationError):
            Settings(**values)
    else:
        assert Settings(**values).voice_enabled
