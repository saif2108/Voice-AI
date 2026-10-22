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
