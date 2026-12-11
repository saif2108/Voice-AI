import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from xymphony_rag.embeddings import EmbeddingInitializationError, LocalEmbeddingProvider


def test_embedding_failure_cannot_silently_produce_hash_vectors(monkeypatch):
    def broken_model(*args, **kwargs):
        raise ImportError("DLL unavailable")

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(
            SentenceTransformer=broken_model,
        ),
    )
    with pytest.raises(RuntimeError, match="could not initialize"):
        LocalEmbeddingProvider()


@pytest.mark.parametrize("cause", [ImportError("missing native dependency"), OSError("blocked")])
def test_permanent_embedding_initialization_is_classified_without_input(monkeypatch, cause):
    if isinstance(cause, OSError):
        cause.winerror = 4551

    def broken_model(*args, **kwargs):
        raise cause

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=broken_model)
    )
    with pytest.raises(EmbeddingInitializationError) as caught:
        LocalEmbeddingProvider()
    assert caught.value.code == "embedding_initialization_failed"
    assert not caught.value.retryable
    assert caught.value.__cause__ is cause


def test_unclassified_initialization_can_still_retry():
    error = EmbeddingInitializationError("test", TimeoutError("temporary network error"))
    assert error.retryable


@pytest.mark.asyncio
@pytest.mark.parametrize("permanent", [True, False])
async def test_worker_records_safe_embedding_category_and_retry_policy(
    monkeypatch, caplog, permanent
):
    from xymphony_api.logging import JsonFormatter
    from xymphony_runtime_worker.background import execute_job

    cause = OSError("TEST-SENSITIVE-MARKER") if permanent else TimeoutError("TEST-SENSITIVE-MARKER")
    if permanent:
        cause.winerror = 4551
    error = EmbeddingInitializationError("test", cause)

    def fail_index(*args):
        raise error

    recorded = []
    ledger = SimpleNamespace(factory=None, fail=lambda job, **kwargs: recorded.append(kwargs))
    job = SimpleNamespace(kind="document_index", id=uuid4())
    monkeypatch.setattr("xymphony_runtime_worker.background.execute_index", fail_index)
    await execute_job(ledger, job)
    assert recorded == [{"category": "embedding_initialization_failed", "retryable": not permanent}]
    record = next(r for r in caplog.records if r.message == "background_job_failed")
    payload = json.loads(JsonFormatter().format(record))
    assert payload["exception_type"] == "EmbeddingInitializationError"
    assert payload["cause_type"] == type(cause).__name__
    assert payload["cause_code"] == (4551 if permanent else None)
    assert payload["stage"] == "document_index"
    assert "TEST-SENSITIVE-MARKER" not in json.dumps(payload)
