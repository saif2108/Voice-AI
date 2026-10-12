import logging
from threading import BoundedSemaphore
from typing import cast

_encode_slots = BoundedSemaphore(1)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class EmbeddingInitializationError(RuntimeError):
    """Safe failure classification; never retain model URLs or input content."""

    code = "embedding_initialization_failed"

    def __init__(self, model_name: str, cause: Exception) -> None:
        super().__init__(
            f"Embedding model {model_name} could not initialize. "
            "Repair the local sentence-transformers environment and model cache."
        )
        self.cause_type = type(cause).__name__
        self.cause_code = getattr(cause, "winerror", None)
        # A missing/blocked native dependency will not heal by retrying the job.
        # Other initialization failures can still be transient (e.g. networking).
        self.retryable = not (
            isinstance(cause, ImportError) or self.cause_code in {4551, 577, 126, 193}
        )


class LocalEmbeddingProvider:
    def __init__(self, model_name: str = DEFAULT_MODEL, *, revision: str | None = None) -> None:
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(model_name, revision=revision)
        except Exception as exc:
            raise EmbeddingInitializationError(model_name, exc) from exc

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
