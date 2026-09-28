import logging

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"


class LocalEmbeddingProvider:
    def __init__(self, model_name: str = DEFAULT_MODEL) -> None:
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(model_name)
        except Exception as exc:
            logger.warning(
                "SentenceTransformer('%s') could not be initialized (%s); "
                "using deterministic fallback embeddings.",
                model_name,
                exc,
            )
            self._model = None

    @property
    def is_fallback(self) -> bool:
        """Indicates whether the provider is operating in fallback mode."""
        return self._model is None

    def embed(self, text: str) -> list[float]:
        """Create an embedding for one piece of text."""
        if self._model is not None:
            return self._model.encode(
                text,
                normalize_embeddings=True,
            ).tolist()

        # Deterministic 384-dimensional fallback when model cannot be loaded
        import hashlib
        import math

        h = hashlib.sha256(text.encode("utf-8")).digest()
        vec = [(b / 255.0) - 0.5 for b in h]
        while len(vec) < 384:
            h = hashlib.sha256(bytes(h)).digest()
            vec.extend([(b / 255.0) - 0.5 for b in h])
        vec = vec[:384]
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        """Create embeddings for multiple pieces of text."""
        if not texts:
            return []

        if self._model is not None:
            embeddings = self._model.encode(
                texts,
                normalize_embeddings=True,
            )
            return embeddings.tolist()

        return [self.embed(t) for t in texts]

