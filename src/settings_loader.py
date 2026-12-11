import json
import os
from pathlib import Path


DEFAULTS = {
    "backend": "llamacpp",
    "generation_model_directories": [],
    "generation_model_files": [],
    "scan_installed_model_stores": False,
    "auto_discover_common_models": True,
    "auto_discover_prism": True,
    "prism_executable": "",
    "prism_sha256": "",
    "prism_cpu_sha256": "",
    "prism_gpu_layers": 99,
    "inference_device": "auto",
    "database_encryption": "sqlcipher",
    "remember_documents_folder": False,
    "redact_sensitive_data": True,
    "top_k": 4,
    "llamacpp_context_size": 4096,
    "llamacpp_threads": 0,
    "llamacpp_gpu_layers": 0,
    "llamacpp_max_tokens": 512,
    "reasoning_budget_0256": None,
    "llamacpp_timeout": 300,
    "verify_runtime_manifest": True,
    "embedding_backend": "none",
    "embedding_model": "",
    "embedding_pooling": "mean",
    "embedding_normalize": 2,
    "embedding_batch_size": 4,
    "embedding_query_prefix": "",
    "embedding_document_prefix": "",
    "semantic_min_score": 0.35,
    "ranking_policy": "neural_only",
    "vague_hybrid_enabled": False,
    "recursive_indexing": True,
    "max_document_mb": 256,
    "max_extracted_chars": 20000000,
    "max_chunks_per_file": 20000,
    "max_question_chars": 12000,
}


def _valid_value(key, value):
    if key in {"backend"}:
        return isinstance(value, str) and value == "llamacpp"
    if key == "reasoning_budget_0256":
        return value is None or (type(value) is int and value >= 1)
    if key == "prism_executable":
        return isinstance(value, str) and len(value) <= 4096
    if key in {"prism_sha256", "prism_cpu_sha256"}:
        return isinstance(value, str) and (not value or (len(value) == 64 and all(c in "0123456789abcdefABCDEF" for c in value)))
    if key == "generation_model_files":
        return (isinstance(value, list) and len(value) <= 40
                and all(isinstance(v, str) and 0 < len(v) <= 4096 for v in value))
    if key == "generation_model_directories":
        return (isinstance(value, list) and len(value) <= 20
                and all(isinstance(v, str) and 0 < len(v) <= 4096 for v in value))
    if key in {"scan_installed_model_stores", "auto_discover_common_models", "auto_discover_prism"}:
        return isinstance(value, bool)
    if key == "ranking_policy":
        return isinstance(value, str) and value in {"neural_only", "m3_first", "ensemble_rrf"}
    if key == "vague_hybrid_enabled":
        return isinstance(value, bool)
    if key == "inference_device":
        return isinstance(value, str) and value in {"auto", "gpu", "cpu"}
    if key == "database_encryption":
        return isinstance(value, str) and value in {"none", "sqlcipher"}
    if key == "embedding_backend":
        return isinstance(value, str) and value in {"none", "llamacpp", "sentence_transformers"}
    if key == "embedding_pooling":
        return isinstance(value, str) and value in {"mean", "cls", "last", "rank", "none"}
    if key in {"verify_runtime_manifest", "recursive_indexing", "remember_documents_folder", "redact_sensitive_data"}:
        return isinstance(value, bool)
    if key in {
        "prism_gpu_layers", "top_k", "llamacpp_context_size", "llamacpp_threads", "llamacpp_gpu_layers",
        "llamacpp_max_tokens", "llamacpp_timeout", "embedding_normalize", "embedding_batch_size",
        "max_document_mb", "max_extracted_chars", "max_chunks_per_file", "max_question_chars",
    }:
        return isinstance(value, int) and not isinstance(value, bool)
    if key == "semantic_min_score":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and -1.0 <= float(value) <= 1.0
    if key in {"embedding_model", "embedding_query_prefix", "embedding_document_prefix"}:
        return isinstance(value, str)
    return False


def load_settings(path: str | Path):
    """Load local settings, returning (settings, warnings).

    Invalid or unknown fields never become active silently: defaults are kept and a
    warning can be surfaced by the UI.
    """
    path = Path(path)
    settings = dict(DEFAULTS)
    warnings = []
    if not path.exists():
        return settings, warnings
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return settings, [f"settings.json non valido: {exc}"]
    if not isinstance(raw, dict):
        return settings, ["settings.json deve contenere un oggetto JSON"]
    for key, value in raw.items():
        if key not in DEFAULTS:
            warnings.append(f"Impostazione sconosciuta ignorata: {key}")
            continue
        if not _valid_value(key, value):
            warnings.append(f"Valore non valido ignorato per: {key}")
            continue
        settings[key] = value
    if settings["top_k"] < 1:
        warnings.append("top_k deve essere >= 1; usato valore predefinito")
        settings["top_k"] = DEFAULTS["top_k"]
    if settings["embedding_batch_size"] < 1:
        warnings.append("embedding_batch_size deve essere >= 1; usato valore predefinito")
        settings["embedding_batch_size"] = DEFAULTS["embedding_batch_size"]
    for key in ("max_document_mb", "max_extracted_chars", "max_chunks_per_file", "max_question_chars"):
        if settings[key] < 1:
            warnings.append(f"{key} deve essere >= 1; usato valore predefinito")
            settings[key] = DEFAULTS[key]
    if settings["llamacpp_context_size"] < 128:
        warnings.append("llamacpp_context_size troppo piccolo; usato valore predefinito")
        settings["llamacpp_context_size"] = DEFAULTS["llamacpp_context_size"]
    return settings, warnings


def save_setting(path: str | Path, key: str, value) -> None:
    """Persist one validated non-secret setting atomically."""
    if key not in DEFAULTS or not _valid_value(key, value):
        raise ValueError(f"Impostazione non valida: {key}")
    path = Path(path)
    raw = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            raw = {}
    raw[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def save_settings_bulk(path: str | Path, values: dict) -> None:
    """Persist several validated settings in one atomic file replacement."""
    if not isinstance(values, dict) or any(key not in DEFAULTS or not _valid_value(key, value)
                                                for key, value in values.items()):
        raise ValueError("Impostazioni non valide")
    path = Path(path)
    raw = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            raw = {}
    raw.update(values)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
