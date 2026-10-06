import sys
from types import SimpleNamespace

import pytest

from xymphony_rag.embeddings import LocalEmbeddingProvider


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
