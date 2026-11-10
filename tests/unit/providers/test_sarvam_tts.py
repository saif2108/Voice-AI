"""Offline Sarvam contract tests. All HTTP is intercepted; no real credentials."""

import asyncio
import base64
import io
import json
import wave

import httpx
import pytest

from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_contracts.tts import TTSRequest
from xymphony_providers.sarvam_tts import SarvamTTSProvider
from xymphony_runtime.cancellation import EventCancellationToken

SECRET = "synthetic-test-key"
PCM = b"\x01\x02" * 20000


async def test_old_stream_cleanup_cannot_erase_new_stream_audio():
    provider = SarvamTTSProvider(
        api_key=SECRET,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, content=b"\x01\x02" * 640, headers={"content-type": "audio/pcm"}
            )
        ),
    )
    old = provider.stream(request(params={"streaming": True}), cancel=EventCancellationToken())
    new = provider.stream(request(params={"streaming": True}), cancel=EventCancellationToken())
    old_chunk = await anext(old)
    new_chunk = await anext(new)
    await old.aclose()
    assert provider.resolve_output_audio(old_chunk.audio_ref) is None
    assert provider.resolve_output_audio(new_chunk.audio_ref).data == b"\x01\x02" * 320
    await new.aclose()
    assert provider._audio_bytes == 0 and provider._audio == {}


def test_effective_profile_records_override_without_text_or_credentials():
    default = SarvamTTSProvider(api_key=SECRET)
    overridden = SarvamTTSProvider(api_key=SECRET, pace_override=0.95)
    req = request(text="private synthetic text")
    profile = overridden.speech_profile(req)
    assert profile["pace"] == 0.95
    assert profile["digest"] != default.speech_profile(req)["digest"]
    assert SECRET not in str(profile) and req.text not in str(profile)


def wav_bytes(pcm=PCM, *, rate=16000, channels=1, width=2):
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(pcm)
    return output.getvalue()


def response(wav=None):
    return httpx.Response(
        200, json={"audios": [base64.b64encode(wav if wav is not None else wav_bytes()).decode()]}
    )


def request(**changes):
    if "params" in changes:
        changes["params"] = {"streaming": False, **changes["params"]}
    return TTSRequest.model_validate(
        dict(
            provider_key="sarvam",
            voice_ref="simran_en_customer",
            text="Synthetic test sentence.",
            params={"streaming": False},
        )
        | changes
    )


async def collect(provider, req=None, cancel=None):
    return [
        chunk
        async for chunk in provider.stream(
            req or request(), cancel=cancel or EventCancellationToken()
        )
    ]


@pytest.mark.parametrize("streaming", [False, True])
async def test_operator_pace_preserves_pinned_request_and_audio(streaming):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return (
            httpx.Response(200, content=PCM, headers={"content-type": "audio/pcm"})
            if streaming
            else response()
        )

    provider = SarvamTTSProvider(
        api_key=SECRET, pace_override=0.95, transport=httpx.MockTransport(handler)
    )
    req = request(params={"streaming": streaming, "speed": 1.0})
    original = req.model_dump()
    recovered = []
    async for chunk in provider.stream(req, cancel=EventCancellationToken()):
        if not chunk.is_final:
            recovered.append(provider.resolve_output_audio(chunk.audio_ref).data)
    assert b"".join(recovered) == PCM
    assert len(seen) == 1 and seen[0]["pace"] == 0.95
    assert seen[0]["speaker"] == "simran_en_customer"
    assert seen[0]["model"] == "bulbul:v4-flash"
    assert req.model_dump() == original


@pytest.mark.parametrize("pace", [True, 0.49, 2.01, float("nan"), float("inf")])
def test_invalid_operator_pace_rejected(pace):
    with pytest.raises(ValueError, match="SARVAM_TTS_PACE"):
        SarvamTTSProvider(api_key=SECRET, pace_override=pace)


@pytest.mark.parametrize("short_opener", [False, True])
async def test_long_text_prefers_sentence_boundary_without_losing_claim_details(short_opener):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content)["text"])
        return httpx.Response(200, content=b"\x01\x02", headers={"content-type": "audio/pcm"})

    first = "The incident happened at Synthetic Orchard Road. " * 45
    text = first + "The reference is CLAIM-4827 and the amount is 1234.50. " * 20
    if short_opener:
        text = "Hello. " + "claim details " * 220
    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    async for chunk in provider.stream(
        request(text=text, params={"streaming": True}), cancel=EventCancellationToken()
    ):
        if not chunk.is_final:
            provider.resolve_output_audio(chunk.audio_ref)
    assert "".join(seen) == text
    assert len(seen) == 2 and all(len(part) <= 2500 for part in seen)
    assert len(seen[0]) >= 1250
    if not short_opener:
        assert seen[0].endswith(".")


@pytest.mark.parametrize(
    ("model", "speaker"), [("bulbul:v4-flash", "simran_en_customer"), ("bulbul:v3", "shubh")]
)
async def test_request_and_wav_pcm_conversion(model, speaker):
    seen = []

    def handler(req):
        seen.append(req)
        assert req.url == "https://api.sarvam.ai/text-to-speech"
        assert req.headers["api-subscription-key"] == SECRET
        assert json.loads(req.content) == dict(
            text="Synthetic test sentence.",
            model=model,
            speaker=speaker,
            language_code="hi-IN",
            pace=0.9,
            temperature=0.6,
            speech_sample_rate=16000,
            output_audio_codec="wav",
        )
        return response()

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    chunks = await collect(
        provider,
        request(
            voice_ref=speaker, params={"model_id": model, "language_code": "hi-IN", "speed": 0.9}
        ),
    )
    recovered = []
    for chunk in chunks[:-1]:
        frame = provider.resolve_output_audio(chunk.audio_ref)
        assert frame.sample_rate_hz == 16000 and frame.channels == 1
        assert len(frame.data) <= 32000 and len(frame.data) % 2 == 0
        recovered.append(frame.data)
        assert provider.resolve_output_audio(chunk.audio_ref) is None
    assert b"".join(recovered) == PCM
    assert chunks[-1].is_final
    assert provider.resolve_output_audio(chunks[-1].audio_ref) is None
    assert len(seen) == 1 and SECRET not in repr(chunks)


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "invalid_request"),
        (401, "auth"),
        (403, "auth"),
        (422, "invalid_request"),
        (429, "rate_limit"),
        (500, "provider"),
        (503, "provider"),
    ],
)
async def test_http_errors_are_sanitized_and_not_replayed(status, code):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(status, text=SECRET + " sensitive claim content")

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as caught:
        await collect(provider)
    assert caught.value.code.value == code
    assert not caught.value.retryable
    assert SECRET not in str(caught.value) and "sensitive" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert len(seen) == 1


@pytest.mark.parametrize(
    "params",
    [
        {"model_id": "wrong"},
        {"model_id": "bulbul:v3"},
        {"language_code": "fr-FR"},
        {"language_code": "ml-IN"},
        {"output_format": "mp3"},
        {"speed": True},
        {"speed": 0.4},
        {"speed": 3},
        {"model_id": []},
        {"language_code": []},
        {"temperature": 2},
        {"pitch": 1},
    ],
)
async def test_invalid_config_is_rejected_before_http(params):
    def handler(_):
        pytest.fail("Invalid config reached HTTP")

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as caught:
        await collect(provider, request(params=params))
    assert caught.value.code == ProviderErrorCode.INVALID_REQUEST


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"audios": []},
        {"audios": [""]},
        {"audios": ["!!!"]},
        {"audios": [12]},
        {"audios": ["a", "b"]},
        [],
        None,
    ],
)
async def test_malformed_response(payload):
    provider = SarvamTTSProvider(
        api_key=SECRET,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=json.dumps(payload))),
    )
    with pytest.raises(ProviderError, match="invalid speech audio"):
        await collect(provider)


@pytest.mark.parametrize(
    "audio",
    [
        b"not wav",
        wav_bytes(b""),
        wav_bytes(rate=24000),
        wav_bytes(channels=2),
        wav_bytes(width=1),
        wav_bytes()[:-1],
    ],
    ids=["not-wav", "empty", "wrong-rate", "stereo", "wrong-width", "truncated"],
)
async def test_invalid_wav_never_reaches_transport(audio):
    provider = SarvamTTSProvider(
        api_key=SECRET, transport=httpx.MockTransport(lambda _: response(audio))
    )
    with pytest.raises(ProviderError):
        await collect(provider)
    assert not provider._audio


async def test_timeout_and_network_error_are_sanitized():
    for exception, code in [
        (httpx.ReadTimeout(SECRET), ProviderErrorCode.TIMEOUT),
        (httpx.ConnectError(SECRET), ProviderErrorCode.PROVIDER),
    ]:

        def handler(_, exception=exception):
            raise exception

        provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
        with pytest.raises(ProviderError) as caught:
            await collect(provider)
        assert caught.value.code == code and SECRET not in str(caught.value)


@pytest.mark.parametrize("token_cancel", [True, False])
async def test_inflight_token_and_task_cancellation_close_http(token_cancel):
    entered, closed = asyncio.Event(), asyncio.Event()

    async def handler(_):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    token = EventCancellationToken()
    task = asyncio.create_task(collect(provider, cancel=token))
    await asyncio.wait_for(entered.wait(), 1)
    if token_cancel:
        token.cancel()
        assert await asyncio.wait_for(task, 1) == []
    else:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert closed.is_set() and not provider._audio


async def test_precancelled_does_not_request_and_long_text_is_bounded():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content)["text"])
        return response()

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    token = EventCancellationToken()
    token.cancel()
    assert await collect(provider, cancel=token) == [] and not seen
    text = "Synthetic phrase. " * 400
    async for chunk in provider.stream(request(text=text), cancel=EventCancellationToken()):
        provider.resolve_output_audio(chunk.audio_ref)
    assert "".join(seen) == text and all(len(part) <= 2500 for part in seen)


async def test_response_and_unconsumed_audio_capacity():
    provider = SarvamTTSProvider(
        api_key=SECRET,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"x" * (3 * 1024 * 1024 + 1))
        ),
    )
    with pytest.raises(ProviderError, match="capacity"):
        await collect(provider)
    provider = SarvamTTSProvider(
        api_key=SECRET, transport=httpx.MockTransport(lambda _: response(wav_bytes(bytes(1600000))))
    )
    with pytest.raises(ProviderError, match="capacity"):
        await collect(provider, request(text="x" * 3000))
    assert not provider._audio


def test_registry_missing_key_and_server_only(monkeypatch):
    from xymphony_providers.registry import create_tts_provider

    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="SARVAM_API_KEY"):
        create_tts_provider("sarvam", voice_ref="simran_en_customer")
    monkeypatch.setenv("SARVAM_API_KEY", SECRET)
    assert isinstance(
        create_tts_provider("sarvam", voice_ref="simran_en_customer"), SarvamTTSProvider
    )


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize(
    "model,speaker", [("bulbul:v3", "shubh"), ("bulbul:v4-flash", "simran_en_customer")]
)
async def test_optional_dictionary_forwarded_without_rewriting_vehicle(streaming, model, speaker):
    # Documented upload-file shape; candidate pronunciation, NOT listening evidence.
    dictionary = {"pronunciations": {"en-IN": {"vehicle": "vee uh kuhl"}}}
    assert dictionary["pronunciations"]["en-IN"]["vehicle"] == "vee uh kuhl"
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        assert req.url.path == ("/text-to-speech/stream" if streaming else "/text-to-speech")
        return (
            httpx.Response(200, content=PCM, headers={"content-type": "audio/pcm"})
            if streaming
            else response()
        )

    provider = SarvamTTSProvider(
        api_key=SECRET, pace_override=0.95, transport=httpx.MockTransport(handler)
    )
    req = request(
        text="The vehicle is parked safely.",
        voice_ref=speaker,
        params={"model_id": model, "streaming": streaming, "dict_id": "p_synthetic_vehicle"},
    )
    original = req.model_dump()
    await collect(provider, req)
    assert seen[0]["dict_id"] == "p_synthetic_vehicle"
    assert seen[0]["text"] == req.text and seen[0]["speaker"] == speaker
    assert seen[0]["pace"] == 0.95 and req.model_dump() == original
    profile = provider.speech_profile(req)
    assert "dictionary_id_sha256" in profile
    assert "p_synthetic_vehicle" not in json.dumps(profile)
    assert (
        provider.speech_profile(
            request(voice_ref=speaker, params={"model_id": model, "streaming": streaming})
        )["digest"]
        != profile["digest"]
    )


@pytest.mark.parametrize("dictionary", [None, ""])
async def test_dictionary_null_omitted_empty_rejected(dictionary):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return response()

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    if dictionary is None:
        await collect(provider, request(params={"dict_id": None}))
        assert "dict_id" not in seen[0]
    else:
        with pytest.raises(ProviderError) as caught:
            await collect(provider, request(params={"dict_id": dictionary}))
        assert caught.value.code == ProviderErrorCode.INVALID_REQUEST and not seen


@pytest.mark.parametrize(
    "dictionary", [True, 7, [], {}, " p_id", "p_id ", "p\nid", "p\0id", "x" * 257]
)
async def test_invalid_dictionary_never_reaches_http(dictionary):
    def handler(_):
        pytest.fail("Invalid pronunciation configuration reached HTTP")

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as caught:
        await collect(provider, request(params={"dict_id": dictionary}))
    assert caught.value.code == ProviderErrorCode.INVALID_REQUEST


def test_dictionary_survives_agent_snapshot_validation_and_changes_config_hash():
    from tests.helpers import make_agent_version

    tts = {
        "provider_key": "sarvam",
        "voice_ref": "simran_en_customer",
        "params": {"model_id": "bulbul:v4-flash", "dict_id": "p_synthetic_vehicle"},
    }
    version = make_agent_version(tts=tts)
    assert version.tts.params["dict_id"] == "p_synthetic_vehicle"
    without = make_agent_version(tts={**tts, "params": {"model_id": "bulbul:v4-flash"}})
    assert version.config_hash != without.config_hash


@pytest.mark.parametrize("streaming", [False, True])
async def test_vendor_rejected_dictionary_is_not_retried_without_it(streaming):
    calls = []

    def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(422, text="synthetic private rejection")

    provider = SarvamTTSProvider(api_key=SECRET, transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError) as caught:
        await collect(provider, request(params={"streaming": streaming, "dict_id": "p_missing"}))
    assert caught.value.code == ProviderErrorCode.INVALID_REQUEST
    assert len(calls) == 1 and calls[0]["dict_id"] == "p_missing"
    assert "private" not in str(caught.value)
