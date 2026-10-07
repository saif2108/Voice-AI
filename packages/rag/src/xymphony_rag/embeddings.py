import logging
from threading import BoundedSemaphore
from typing import cast

_encode_slots = BoundedSemaphore(1)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class LocalEmbeddingProvider:
    def __init__(self, model_name: str = DEFAULT_MODEL, *, revision: str | None = None) -> None:
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(model_name, revision=revision)
        except Exception as exc:
            raise RuntimeError(
                f"Embedding model {model_name} could not initialize. "
                "Repair the local sentence-transformers environment and model cache."
            ) from exc

    @property
    def is_fallback(self) -> bool:
        """Indicates whether the provider is operating in fallback mode."""
        return False

    def embed(self, text: str) -> list[float]:
        """Create an embedding for one piece of text."""
        if not _encode_slots.acquire(timeout=15):
            raise RuntimeError("embedding capacity exhausted")
        try:
            return cast(list[float], self._model.encode(text, normalize_embeddings=True).tolist())
        finally:
            _encode_slots.release()

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        """Create embeddings for multiple pieces of text."""
        if not texts:
            return []

        if not _encode_slots.acquire(timeout=15):
            raise RuntimeError("embedding capacity exhausted")
        try:
            return cast(
                list[list[float]],
                self._model.encode(texts, normalize_embeddings=True, batch_size=16).tolist(),
            )
        finally:
            _encode_slots.release()
