"""Synthetic bytes + HTTP MockTransport only; no external audio processing."""

import hashlib
import json

import httpx
import pytest

from xymphony_api.claims.assemblyai_transcription import (
    AssemblyAIPostCall,
    AudioSTTSettings,
    configured_transcriber,
    convert,
)
from xymphony_contracts.provider import ProviderError

AUDIO = b"RIFF-synthetic-unit-test-not-a-recording"
SHA = hashlib.sha256(AUDIO).hexdigest()


class MemoryCheckpoint:
    def __init__(self):
        self.state = {}
        self.history = []

    def read(self, sha):
        assert sha == SHA
        return dict(self.state)

    def save(self, state):
        self.state = dict(state)
        self.history.append(dict(state))


def settings(**kwargs):
    return AudioSTTSettings(enabled=True, upload_authorized=True, **kwargs)


def response(status="completed"):
    return {
        "id": "transcript-1",
        "status": status,
        "language_code": "en",
        "utterances": [
            {
                "text": "Synthetic fixture text",
                "start": 10,
                "end": 500,
                "speaker": "A",
                "confidence": 0.9,
            },
        ],
    }


def adapter(checkpoint, handler, config=None):
    return AssemblyAIPostCall(
        checkpoint,
        api_key="unit-test-key",
        settings=config or settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_success_has_durable_intent_before_each_post_and_honest_speaker():
    cp = MemoryCheckpoint()
    calls = []

    def handle(request):
        calls.append((request.method, request.url.path))
        if request.url.path.endswith("/upload"):
            assert cp.state["phase"] == "uploading" and request.content == AUDIO
            assert request.headers["content-type"] == "application/octet-stream"
            return httpx.Response(
                200, json={"upload_url": "https://cdn.assemblyai.com/upload/test"}
            )
        if request.method == "POST":
            assert cp.state["phase"] == "submitting"
            assert json.loads(request.content)["speech_models"] == ["universal-2"]
            return httpx.Response(200, json={"id": "transcript-1"})
        assert cp.state["id"] == "transcript-1"
        return httpx.Response(200, json=response())

    result = adapter(cp, handle).transcribe(AUDIO, "audio/wav", SHA)
    assert result.state == "complete" and result.provider == "assemblyai"
    assert result.segments[0].speaker == "unknown"
    assert result.segments[0].start_ms == 10 and result.segments[0].confidence == 0.9
    assert [s["phase"] for s in cp.history] == ["uploading", "submitting", "submitted"]
    assert len(calls) == 3
    assert "unit-test-key" not in json.dumps(cp.state) and "upload_url" not in cp.state


def test_ambiguous_submission_is_not_repeated_after_process_recreation():
    cp = MemoryCheckpoint()

    def handle(request):
        if request.url.path.endswith("upload"):
            return httpx.Response(
                200, json={"upload_url": "https://cdn.assemblyai.com/upload/test"}
            )
        raise httpx.ReadTimeout("secret provider error", request=request)

    with pytest.raises(ProviderError) as failure:
        adapter(cp, handle).transcribe(AUDIO, "audio/wav", SHA)
    assert failure.value.retryable is False and "secret" not in str(failure.value)
    assert cp.state["phase"] == "submitting"
    with pytest.raises(ProviderError, match="submission_uncertain"):
        adapter(cp, lambda _: pytest.fail("must not resubmit")).transcribe(AUDIO, "audio/wav", SHA)


@pytest.mark.parametrize("status", [429, 503])
def test_retry_polls_known_id_without_reupload_or_resubmit(status):
    cp = MemoryCheckpoint()
    cp.state = {"hash": SHA, "phase": "submitted", "id": "transcript-1"}
    requests = []

    def fail(request):
        requests.append(request)
        return httpx.Response(status)

    with pytest.raises(ProviderError) as error:
        adapter(cp, fail).transcribe(AUDIO, "audio/wav", SHA)
    assert error.value.retryable
    result = adapter(cp, lambda r: httpx.Response(200, json=response())).transcribe(
        AUDIO,
        "audio/wav",
        SHA,
    )
    assert result.state == "complete" and all(r.method == "GET" for r in requests)


@pytest.mark.parametrize(
    "data", [response("error"), response("unexpected"), {**response(), "id": "other"}]
)
def test_provider_failure_and_identity_mismatch_are_bounded(data):
    cp = MemoryCheckpoint()
    cp.state = {"hash": SHA, "phase": "submitted", "id": "transcript-1"}
    with pytest.raises(ProviderError) as error:
        adapter(cp, lambda _: httpx.Response(200, json=data)).transcribe(AUDIO, "audio/wav", SHA)
    assert not error.value.retryable


def test_timeout_preserves_submitted_id(monkeypatch):
    cp = MemoryCheckpoint()
    cp.state = {"hash": SHA, "phase": "submitted", "id": "transcript-1"}
    clock = iter([0, 0, 50])
    monkeypatch.setattr(
        "xymphony_api.claims.assemblyai_transcription.time.monotonic", lambda: next(clock)
    )
    with pytest.raises(ProviderError, match="deadline") as error:
        adapter(cp, lambda _: httpx.Response(200, json=response("processing"))).transcribe(
            AUDIO,
            "audio/wav",
            SHA,
        )
    assert error.value.retryable and cp.state["id"] == "transcript-1"


@pytest.mark.parametrize("config", [AudioSTTSettings(), AudioSTTSettings(enabled=True)])
def test_both_gates_required_before_any_network(config):
    with pytest.raises(ProviderError, match="not_authorized"):
        adapter(MemoryCheckpoint(), lambda _: pytest.fail("network forbidden"), config).transcribe(
            AUDIO,
            "audio/wav",
            SHA,
        )


def test_factory_disabled_without_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("CLAIM_AUDIO_STT_ENABLED", "false")
    assert configured_transcriber(None, None) is None


def test_invalid_hash_never_uploads():
    with pytest.raises(ProviderError, match="input_invalid"):
        adapter(MemoryCheckpoint(), lambda _: pytest.fail("network forbidden")).transcribe(
            AUDIO,
            "audio/wav",
            "0" * 64,
        )


def test_conversion_bounds_and_no_invented_timestamps():
    result = convert({"text": "Fallback text", "utterances": None})
    assert result.segments[0].start_ms is None and result.segments[0].confidence is None
    assert result.segments[0].speaker == "unknown"
    with pytest.raises(ProviderError, match="segments_invalid"):
        convert({"utterances": [{}] * 501})
