import logging

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class LocalEmbeddingProvider:
    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(model_name)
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
        return self._model.encode(text, normalize_embeddings=True).tolist()

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        """Create embeddings for multiple pieces of text."""
        if not texts:
            return []

        return self._model.encode(texts, normalize_embeddings=True).tolist()

