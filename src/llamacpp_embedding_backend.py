import hashlib
import json
import os
import subprocess
from pathlib import Path

from src.embedding_backend import EmbeddingBackend
from src.runtime_manifest import load_manifest, sha256_file, verify_artifacts
from src.private_temp import private_text_file
from src.offline_env import sanitized_offline_env


class LlamaCppEmbeddingBackend(EmbeddingBackend):
    """Local GGUF embeddings through llama.cpp's dedicated llama-embedding executable.

    No server is started and no network access is performed. Models must already exist
    inside ``models_dir``.
    """

    def __init__(
        self,
        executable,
        models_dir,
        model,
        *,
        timeout=300,
        threads=0,
        gpu_layers=0,
        pooling="mean",
        normalize=2,
        batch_size=4,
        query_prefix="",
        document_prefix="",
        manifest_path=None,
        verify_manifest=True,
    ):
        self.executable = Path(executable)
        self.models_dir = Path(models_dir)
        self.model = model
        self.timeout = int(timeout)
        self.threads = int(threads)
        self.gpu_layers = int(gpu_layers)
        self.pooling = str(pooling)
        self.normalize = int(normalize)
        self.batch_size = max(1, int(batch_size))
        self.query_prefix = str(query_prefix)
        self.document_prefix = str(document_prefix)
        self.manifest_path = Path(manifest_path) if manifest_path else None
        self.verify_manifest = bool(verify_manifest)
        self._verified = False
        self._model_path = None
        self._model_sha256 = None
        self._verified_signature = None

    @staticmethod
    def _model_content_probe(path, size):
        """Cheap content-change probe beyond potentially coarse filesystem timestamps.

        Small files are checked in full. For large GGUFs, fixed-size probes from
        the beginning/middle/end keep repeat identity checks bounded. The SHA-256
        used in identity is still computed over the *entire* file whenever this
        probe or the filesystem signature changes. As with a metadata cache, a
        deliberately modified unsampled area with restored timestamps can evade
        this fast probe; callers must perform a full verification for adversarial
        tampering checks.
        """
        window = 65536
        digest = hashlib.blake2b(digest_size=16)
        digest.update(int(size).to_bytes(8, "little"))
        with path.open("rb") as stream:
            if size <= 3 * window:
                for piece in iter(lambda: stream.read(window), b""):
                    digest.update(piece)
            else:
                for offset in (0, (size - window) // 2, size - window):
                    stream.seek(offset)
                    digest.update(int(offset).to_bytes(8, "little"))
                    digest.update(stream.read(window))
        return digest.hexdigest()

    def _signature(self):
        model_path = self._resolve_model(self.model)
        paths = [self.executable, model_path]
        if self.verify_manifest and self.manifest_path:
            paths.append(self.manifest_path)
        signature = []
        for path in paths:
            if not path.is_file():
                signature.append(None)
            else:
                st = path.stat()
                record = (st.st_size, st.st_mtime_ns, st.st_ctime_ns,
                          st.st_ino, st.st_dev)
                if path == model_path:
                    record += (self._model_content_probe(path, st.st_size),)
                signature.append(record)
        return tuple(signature)

    def verify_runtime(self):
        signature = self._signature()
        if self._verified and signature == self._verified_signature:
            return
        if not self.executable.is_file():
            raise FileNotFoundError(f"Runtime llama-embedding non trovato: {self.executable}")
        if self.verify_manifest:
            if not self.manifest_path or not self.manifest_path.is_file():
                raise FileNotFoundError("Manifest runtime verificato richiesto ma non presente")
            manifest = load_manifest(self.manifest_path)
            errors = verify_artifacts(self.executable.parent, manifest)
            if errors:
                raise RuntimeError("Verifica runtime fallita: " + "; ".join(errors))
        self._model_path = self._resolve_model(self.model)
        # Do not bind a digest to a different on-disk generation if the model
        # changes while hashing. A second mismatch is a hard failure, never a
        # silent reuse of the previous embedding identity.
        for _attempt in range(2):
            digest = sha256_file(self._model_path)
            after = self._signature()
            if after == signature:
                self._model_sha256 = digest
                self._verified_signature = signature
                self._verified = True
                return
            signature = after
        self._verified = False
        raise RuntimeError("Il modello embedding è cambiato durante la verifica")

    def _resolve_model(self, model):
        if not model:
            raise ValueError("È richiesto un modello GGUF dedicato agli embedding")
        candidate = Path(model)
        if not candidate.is_absolute():
            candidate = self.models_dir / candidate
        candidate = candidate.resolve()
        root = self.models_dir.resolve()
        if root != candidate and root not in candidate.parents:
            raise ValueError("Il modello embedding deve trovarsi nella cartella locale configurata")
        if not candidate.is_file() or candidate.suffix.lower() != ".gguf":
            raise FileNotFoundError(f"Modello embedding GGUF non trovato: {candidate}")
        return candidate

    @property
    def identity(self) -> str:
        self.verify_runtime()
        # Exact model digest prevents reuse of vectors produced by replaced/tampered GGUFs.
        return (
            f"llamacpp-embedding:{self._model_path.name}:{self._model_sha256}:"
            f"pool={self.pooling}:norm={self.normalize}:q={self.query_prefix!r}:d={self.document_prefix!r}"
        )

    def _separator_for(self, texts):
        base = "<#SLR_EMBED_SEP#>"
        if all(base not in text for text in texts):
            return base
        index = 1
        while True:
            candidate = f"<#SLR_EMBED_SEP_{index}#>"
            if all(candidate not in text for text in texts):
                return candidate
            index += 1

    def _command(self, prompt_file, separator):
        cmd = [
            str(self.executable),
            "-m", str(self._model_path),
            "-f", str(prompt_file),
            "--pooling", self.pooling,
            "--embd-normalize", str(self.normalize),
            "--embd-output-format", "array",
            "--embd-separator", separator,
            "--log-disable",
            "--offline",
            "--n-gpu-layers", str(self.gpu_layers),
        ]
        if self.threads > 0:
            cmd += ["-t", str(self.threads)]
        return cmd

    def _run_batch(self, texts):
        if not texts:
            return []
        self.verify_runtime()
        separator = self._separator_for(texts)
        prompt = separator.join(texts)
        env = sanitized_offline_env()
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with private_text_file(prompt, prefix="slr-emb-") as prompt_file:
            result = subprocess.run(
                self._command(prompt_file, separator),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout,
                env=env,
                **kwargs,
            )
        if result.returncode != 0:
            # Native stderr may echo entire private documents and source paths.
            # Keep it outside the UI and exception text, even when redaction is off.
            raise RuntimeError(f"llama-embedding non riuscito (codice {result.returncode}); "
                               "verifica modello e runtime embedding")
        raw = result.stdout.decode("utf-8", errors="strict").strip()
        try:
            vectors = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Output embedding non valido: atteso JSON array") from exc
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise RuntimeError(
                f"Numero embedding inatteso: ricevuti {len(vectors) if isinstance(vectors, list) else 'non-list'}, "
                f"attesi {len(texts)}"
            )
        dimensions = {len(vector) for vector in vectors if isinstance(vector, list)}
        if len(dimensions) != 1 or not dimensions or next(iter(dimensions)) == 0:
            raise RuntimeError("Dimensione embedding non valida o incoerente")
        if any(not isinstance(value, (int, float)) for vector in vectors for value in vector):
            raise RuntimeError("Embedding contiene valori non numerici")
        return [[float(value) for value in vector] for vector in vectors]

    def _embed_prefixed(self, texts, prefix):
        prepared = [prefix + str(text) for text in texts]
        output = []
        for start in range(0, len(prepared), self.batch_size):
            output.extend(self._run_batch(prepared[start:start + self.batch_size]))
        return output

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._embed_prefixed(texts, "")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed_prefixed(texts, self.document_prefix)

    def embed_query(self, text: str) -> list[float]:
        return self._embed_prefixed([text], self.query_prefix)[0]
