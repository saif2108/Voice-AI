import json
import logging
from uuid import uuid4

from xymphony_api.logging import JsonFormatter
from xymphony_runtime_worker import health


def test_structured_diagnostics_survive_without_sdk_content():
    record = logging.LogRecord(
        "assemblyai.streaming",
        logging.WARNING,
        "",
        1,
        "private transcript / credential sentinel",
        (),
        None,
    )
    record.failure_category = "rate_limit"
    record.duration_ms = 42
    record.state = "stopped"
    result = JsonFormatter().format(record)
    parsed = json.loads(result)
    assert "sentinel" not in result and "private transcript" not in result
    assert parsed["failure_category"] == "rate_limit" and parsed["duration_ms"] == 42
    assert parsed["state"] == "stopped"


def test_worker_exit_preserves_evidence_and_cannot_clobber_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "gettempdir", lambda: str(tmp_path))
    old, new = uuid4(), uuid4()
    health.record("voice", old)
    health.record_exit("voice", old, "RuntimeError")
    health.record("voice", new)
    health.record_exit("voice", old, "late_exit")
    state = json.loads((tmp_path / "xymphony-voice.json").read_text())
    assert state["status"] == "active" and state["process_id"] == str(new)
    assert state["previous_exit"]["reason"] == "RuntimeError"


async def test_transcript_overflow_fails_closed_with_bounded_queue():
    from xymphony_contracts.provider import ProviderError
    from xymphony_contracts.stt import STTTranscriptChunk
    from xymphony_providers.assemblyai_stt import _AssemblyAISession

    session = _AssemblyAISession("synthetic-key")
    for _ in range(1000):
        session._offer(STTTranscriptChunk(text="synthetic", is_final=False))
    assert session._queue.qsize() <= 64
    assert isinstance(await session._queue.get(), ProviderError)


def test_access_log_does_not_export_private_url_or_client_address():
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("private-address", "GET", "/claims/private-token?token=sentinel", "1.1", 200),
        None,
    )
    encoded = JsonFormatter().format(record)
    assert "sentinel" not in encoded and "private-address" not in encoded
    result = json.loads(encoded)
    assert result["method"] == "GET" and result["status"] == 200


def test_http_spans_use_route_templates_and_cannot_break_requests(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from xymphony_api.main import RequestIdMiddleware

    values = []

    class Span:
        def set_attribute(self, key, value):
            values.append((key, value))
            if key == "http.status_code":
                raise RuntimeError("synthetic telemetry outage")

    class Scope:
        def __enter__(self):
            return Span()

        def __exit__(self, *_):
            pass

    class Tracer:
        def start_as_current_span(self, *args, **kwargs):
            assert kwargs["record_exception"] is False
            return Scope()

    monkeypatch.setattr("xymphony_api.main.trace.get_tracer", lambda _: Tracer())
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)

    @app.get("/private/{private_token}")
    def endpoint(private_token: str):
        return {"ok": True}

    response = TestClient(app).get("/private/sentinel")
    assert response.status_code == 200
    assert ("http.route", "/private/{private_token}") in values
    assert "sentinel" not in str(values)
