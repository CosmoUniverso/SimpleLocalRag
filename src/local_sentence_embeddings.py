"""Optional, offline CPU sentence-transformers embeddings.

Model weights must be provisioned by the user beneath the models/embedding
folder. There are no online downloads or remote execution options.
"""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

from src.embedding_backend import EmbeddingBackend


class LocalSentenceEmbeddingBackend(EmbeddingBackend):
    def __init__(self, models_dir, model, *, batch_size=8, query_prefix="", document_prefix="", device="cpu"):
        self.models_dir = Path(models_dir).resolve()
        self.model = str(model)
        self.batch_size = max(1, int(batch_size))
        self.query_prefix = str(query_prefix)
        self.document_prefix = str(document_prefix)
        self._loaded_model = None
        self._signature = None
        if device not in ("cpu", "cuda"):
            raise ValueError("Dispositivo embedding non valido: CPU o CUDA")
        self.device = device

    def _resolve(self):
        if not self.model.strip():
            raise ValueError("Seleziona una cartella embedding locale (es. multilingual-e5-small)")
        candidate = Path(self.model)
        if not candidate.is_absolute():
            candidate = self.models_dir / candidate
        if candidate.is_symlink() or not candidate.is_dir():
            raise FileNotFoundError("Cartella del modello embedding locale non trovata")
        root = self.models_dir.resolve()
        resolved = candidate.resolve(strict=True)
        if resolved != root and root not in resolved.parents:
            raise ValueError("Il modello embedding deve essere dentro models/embedding")
        if not (resolved / "config.json").is_file():
            raise FileNotFoundError("Il modello embedding deve contenere config.json")
        # Disallow weights stored only as pickle and symlinks to outside the library.
        if not any(resolved.rglob("*.safetensors")):
            raise ValueError("È richiesto un modello con pesi .safetensors")
        if any(p.is_symlink() for p in resolved.rglob("*")):
            raise ValueError("I symlink non sono permessi nella cartella embeddings")
        if any(p.suffix.lower() in {".bin", ".pt", ".pkl", ".pickle", ".ckpt"}
               for p in resolved.rglob("*") if p.is_file()):
            raise ValueError("File di pesi pickle/blobs .bin non autorizzati: usare safetensors")
        return resolved

    @property
    def identity(self):
        root = self._resolve()
        digest = hashlib.sha256()
        # Size and metadata invalidation avoids rehashing GBs of weights each query.
        # Vectors are invalidated if files change; integrity is handled by release hashes.
        for p in sorted(root.rglob("*")):
            if p.is_file():
                stat = p.stat()
                digest.update(str(p.relative_to(root)).encode())
                digest.update(f"{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}".encode())
        return (f"sentence-transformers:{root.name}:{digest.hexdigest()}:"
                f"q={self.query_prefix!r}:d={self.document_prefix!r}")

    def _get_model(self):
        identity = self.identity
        if self._loaded_model is not None and self._signature == identity:
            return self._loaded_model
        # Set offline controls BEFORE importing transformers/huggingface_hub:
        # these libraries can snapshot environment configuration during import.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_DATASETS_OFFLINE"] = "1"
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError("Installa le dipendenze opzionali di requirements-semantic.txt") from exc
        path = self._resolve()
        model = SentenceTransformer(str(path), device=self.device, trust_remote_code=False,
                                    local_files_only=True)
        self._loaded_model = model
        self._signature = identity
        return model

    def _embed(self, texts, prefix):
        if not texts:
            return []
        model = self._get_model()
        prepared = [prefix + str(t) for t in texts]
        vectors = model.encode(prepared, batch_size=self.batch_size,
                               show_progress_bar=False, normalize_embeddings=True,
                               convert_to_numpy=True)
        result = [[float(v) for v in vector] for vector in vectors]
        if len(result) != len(texts) or not all(v and all(math.isfinite(x) for x in v)
                                                  for v in result):
            raise RuntimeError("Embedding non valido o incompleto")
        return result

    def embed(self, texts):
        return self._embed(texts, "")

    def embed_documents(self, texts):
        return self._embed(texts, self.document_prefix)

    def embed_query(self, text):
        return self._embed([text], self.query_prefix)[0]
