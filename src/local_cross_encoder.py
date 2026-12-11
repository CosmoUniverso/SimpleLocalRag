"""Optional fully offline CPU CrossEncoder with safe local safetensors weights.

No Hub URLs, auto download, pickle weights or remote model code are accepted
by the application. The separately invoked provisioning script is responsible
for obtaining a pinned snapshot and its immutable SHA-256 manifest.
"""
from __future__ import annotations

import math
import os
import hashlib
import json
from pathlib import Path


class LocalCrossEncoder:
    def __init__(self, models_dir, model='bge-reranker-v2-m3', *,
                 max_candidates=64, batch_size=4, device="cpu"):
        self.models_dir = Path(models_dir).resolve()
        self.model = str(model)
        self.max_candidates = int(max_candidates)
        self.batch_size = max(1, min(int(batch_size), 16))
        if device not in ("cpu", "cuda"):
            raise ValueError("Dispositivo reranker non valido: CPU o CUDA")
        self.device = device
        self._loaded_model = None
        self._loaded_path = None
        if not 2 <= self.max_candidates <= 256:
            raise ValueError('Budget reranker non valido')

    def _resolve(self):
        root = self.models_dir.resolve()
        candidate = Path(self.model)
        if not candidate.is_absolute():
            candidate = root / candidate
        if candidate.is_symlink() or not candidate.is_dir():
            raise FileNotFoundError('Reranker locale non presente')
        folder = candidate.resolve(strict=True)
        if folder != root and root not in folder.parents:
            raise ValueError('Reranker esterno alla cartella autorizzata')
        files = list(folder.rglob('*'))
        if any(p.is_symlink() for p in files):
            raise ValueError('Symlink nel reranker non ammessi')
        if any(p.is_file() and p.suffix.casefold() in {'.bin','.pt','.pkl','.pickle','.ckpt','.py'} for p in files):
            raise ValueError('File non sicuro nei pesi reranker')
        if not (folder/'config.json').is_file() or not (folder/'model.safetensors').is_file():
            raise ValueError('Configurazione o safetensors mancanti')
        if (folder/'model.safetensors').stat().st_size < 100_000_000:
            raise ValueError('Pesi reranker incompleti')
        return folder

    def _load(self):
        folder = self._resolve()
        if self._loaded_model is not None and self._loaded_path == folder:
            return self._loaded_model
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        os.environ['HF_DATASETS_OFFLINE'] = '1'
        from sentence_transformers import CrossEncoder
        model = CrossEncoder(str(folder), device=self.device, trust_remote_code=False,
                             local_files_only=True, max_length=512)
        self._loaded_model = model
        self._loaded_path = folder
        return model

    def score_pairs(self, question, passages, *, cancel_event=None):
        from src.streaming_process import GenerationCancelled
        if not passages:
            return []
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
        model = self._load()
        # Small batches allow GUI cancellation *between* native CPU calls.
        # An individual predict() is synchronous and cannot be preempted here.
        values = []
        for start in range(0, len(passages), self.batch_size):
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled()
            current = passages[start:start+self.batch_size]
            result = model.predict([(str(question), str(t)) for t in current],
                                   batch_size=self.batch_size, show_progress_bar=False,
                                   convert_to_numpy=True)
            if hasattr(result, 'reshape'):
                result = result.reshape(-1)
            values.extend(float(value) for value in result)
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
        if len(values) != len(passages) or not all(math.isfinite(v) for v in values):
            raise RuntimeError('Punteggi cross-encoder invalidi')
        return values


def verify_pinned_reranker(folder: Path) -> int:
    """Offline SHA-256 check at startup, before enabling downloaded weights.

    A local manifest is integrity metadata, not a publisher signature. This
    function prevents incomplete / replaced local files being auto-loaded.
    """
    root = Path(folder)
    manifest = root / 'slr-reranker-manifest.json'
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError('Manifest del reranker mancante')
    record = json.loads(manifest.read_text(encoding='utf-8'))
    if (record.get('repository') != 'BAAI/bge-reranker-v2-m3' or
            record.get('revision') != 'ec9b3043220656d7f04860fb8aa88bb289eb3408'):
        raise ValueError('Provenienza/revisione del reranker non verificabile')
    entries = record.get('files')
    required = {'README.md','config.json','model.safetensors','sentencepiece.bpe.model',
                'special_tokens_map.json','tokenizer.json','tokenizer_config.json'}
    if not isinstance(entries,dict) or set(entries) != required:
        raise ValueError('File del reranker mancanti o inattesi')
    existing = {q.relative_to(root).as_posix() for q in root.rglob('*')
                if q.is_file() and q.name != manifest.name}
    if existing != required:
        raise ValueError('La cartella del reranker contiene file diversi dal manifest')
    for relative, details in entries.items():
        path = root / relative
        if path.is_symlink() or path.stat().st_size != details.get('size'):
            raise ValueError('Dimensione del modello non valida')
        h = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(4*1024*1024), b''):
                h.update(block)
        if h.hexdigest() != details.get('sha256'):
            raise ValueError('Hash SHA-256 non valido nel reranker')
    return len(entries)


def discover_local_reranker(app_root: Path):
    """Opt-in by explicit installation into the application's portable folder."""
    folder = Path(app_root)/'models'/'reranking'/'bge-reranker-v2-m3'
    if not folder.is_dir():
        return None
    try:
        backend = LocalCrossEncoder(folder.parent, folder.name)
        backend._resolve()
        verify_pinned_reranker(folder)
        return backend
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        # A missing or tampered manifest is *not* permission to load weights.
        # Search remains available through E5, without an unverified model.
        return None
