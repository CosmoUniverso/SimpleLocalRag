from abc import ABC, abstractmethod


class EmbeddingBackend(ABC):
    """Local embedding interface, independent from text generation."""

    @property
    @abstractmethod
    def identity(self) -> str:
        """Stable identifier including model/version used to invalidate cached vectors."""
        raise NotImplementedError

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed corpus passages. Backends may override to add document prefixes."""
        return self.embed(texts)

    def embed_query(self, text: str) -> list[float]:
        """Embed one search query. Backends may override to add query prefixes."""
        return self.embed([text])[0]
