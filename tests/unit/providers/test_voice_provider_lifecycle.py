"""Streaming and SDK cleanup regressions using only mocked provider I/O."""

import asyncio

import httpx
import pytest

from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_contracts.tts import TTSRequest
from xymphony_providers.assemblyai_stt import _AssemblyAISession, _normalize_assemblyai_error
from xymphony_providers.sarvam_tts import SarvamTTSProvider
from xymphony_runtime.cancellation import EventCancellationToken
from xymphony_runtime.runtime import _closing_provider_stream


def request():
    return TTSRequest(
        provider_key="sarvam", voice_ref="simran_en_customer", text="Synthetic stream."
    )


class AudioBody(httpx.AsyncByteStream):
    def __init__(self):
        self.release = asyncio.Event()
        self.closed = False

    async def __aiter__(self):
        yield b"\x01"
        yield b"\x02" * 639
        await self.release.wait()
        yield b"\x03\x04" * 320

    async def aclose(self):
        self.closed = True


async def test_sarvam_delivers_first_pcm_frame_before_response_finishes():
    body = AudioBody()
    requests = []

    def handler(req):
        requests.append(req)
        assert req.url.path == "/text-to-speech/stream"
        assert b'"linear16"' in req.content
        return httpx.Response(200, headers={"content-type": "audio/pcm"}, stream=body)

    provider = SarvamTTSProvider(api_key="synthetic", transport=httpx.MockTransport(handler))
    stream = provider.stream(request(), cancel=EventCancellationToken())
    first = await asyncio.wait_for(anext(stream), 1)
    audio = provider.resolve_output_audio(first.audio_ref)
    assert len(audio.data) == 640 and audio.duration_ms == 20
    assert not body.release.is_set()
    body.release.set()
    chunks = [chunk async for chunk in stream]
    assert chunks[-1].is_final and len(requests) == 1 and body.closed


async def test_streaming_cancellation_closes_socket_without_retry():
    body = AudioBody()
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, headers={"content-type": "audio/pcm"}, stream=body)

    provider = SarvamTTSProvider(api_key="synthetic", transport=httpx.MockTransport(handler))
    token = EventCancellationToken()
    stream = provider.stream(request(), cancel=token)
    first = await anext(stream)
    provider.resolve_output_audio(first.audio_ref)
    waiting = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    token.cancel()
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(waiting, 1)
    assert body.closed and len(seen) == 1 and not provider._audio


@pytest.mark.parametrize(
    ("data", "mime"),
    [
        (b"RIFF" + bytes(1000), "audio/pcm"),
        (b"\x01", "audio/pcm"),
        (b"", "audio/pcm"),
        (b"{}", "application/json"),
    ],
)
async def test_streaming_rejects_invalid_audio(data, mime):
    provider = SarvamTTSProvider(
        api_key="synthetic",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=data, headers={"content-type": mime})
        ),
    )
    with pytest.raises(ProviderError):
        _ = [chunk async for chunk in provider.stream(request(), cancel=EventCancellationToken())]


async def test_real_sdk_error_message_reaches_normalized_capacity_error(monkeypatch):
    from assemblyai.streaming.v3 import RealTimeEvents
    from assemblyai.streaming.v3.models import RealTimeError

    handlers = {}
    closed = []

    class Client:
        _websocket = None

        def on(self, event, callback):
            handlers[event] = callback

        async def connect(self, params):
            pass

        async def disconnect(self, terminate=False):
            closed.append(terminate)

    def factory(options, **kwargs):
        assert options.max_connection_retries == 0
        return Client()

    monkeypatch.setattr("assemblyai.streaming.v3.AsyncRealTimeTranscriber", factory)
    session = _AssemblyAISession("synthetic")
    await session.start(model="universal-streaming", sample_rate_hz=16000)
    await handlers[RealTimeEvents.Error](
        None, RealTimeError("Unauthorized Connection: Too many concurrent sessions", code=1008)
    )
    with pytest.raises(ProviderError) as caught:
        await anext(session.transcripts())
    assert caught.value.code == ProviderErrorCode.RATE_LIMIT
    await session.close()
    assert closed == [False]


def test_capacity_error_is_not_reported_as_invalid_credentials():
    error = _normalize_assemblyai_error(
        Exception("Unauthorized Connection: Too many concurrent sessions (code=1008)")
    )
    assert error.code == ProviderErrorCode.RATE_LIMIT


async def test_sdk_capacity_failure_activates_admission_cooldown_without_retry():
    from assemblyai.streaming.v3.models import RealTimeError

    from xymphony_api.provider_admission import ProviderAdmission

    calls = []
    cooldown = False

    class Provider:
        async def transcribe(self):
            calls.append("connect")
            raise _normalize_assemblyai_error(
                RealTimeError("Unauthorized Connection: Too many concurrent sessions", code=1008)
            )
            yield  # pragma: no cover

    def acquire(token):
        if cooldown:
            raise ProviderError(
                code=ProviderErrorCode.RATE_LIMIT,
                message="Provider account is busy; try again later",
                provider_key="assemblyai",
                retryable=True,
            )

    def release(token, *, rate_limited):
        nonlocal cooldown
        cooldown = rate_limited

    admission = object.__new__(ProviderAdmission)
    admission.provider = Provider()
    admission.provider_key = "assemblyai"
    admission.deadline = 10
    admission.cooldown = 30
    admission.acquire = acquire
    admission.release = release
    for _ in range(2):
        with pytest.raises(ProviderError) as caught:
            _ = [chunk async for chunk in admission.transcribe()]
        assert caught.value.code == ProviderErrorCode.RATE_LIMIT
    assert calls == ["connect"] and cooldown


async def test_provider_stream_is_closed_before_early_return_finishes():
    closed = []

    async def source():
        try:
            yield 1
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            closed.append(True)

    async with _closing_provider_stream(source()) as stream:
        async for _ in stream:
            break
    assert closed == [True]
