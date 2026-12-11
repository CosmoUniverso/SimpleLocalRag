from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class BackendCapabilities:
    generation: bool = True
    embeddings: bool = False


class InferenceBackend(ABC):
    """Engine-agnostic interface for local inference backends."""

    @abstractmethod
    def generate(self, prompt: str, model: str | None = None) -> str:
        raise NotImplementedError

    def list_models(self) -> list[str]:
        return []

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities()
