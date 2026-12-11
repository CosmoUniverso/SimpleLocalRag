import os
from src.config import (
    BACKEND, INFERENCE_DEVICE,
    AUTO_DISCOVER_PRISM, PRISM_EXECUTABLE, PRISM_SHA256, PRISM_CPU_SHA256, PRISM_GPU_LAYERS,
    EMBEDDING_BACKEND,
    LLAMACPP_CONTEXT_SIZE,
    LLAMACPP_EMBEDDING_BATCH_SIZE,
    LLAMACPP_EMBEDDING_DOCUMENT_PREFIX,
    LLAMACPP_EMBEDDING_MODEL,
    LLAMACPP_EMBEDDING_MODELS_DIR,
    LLAMACPP_EMBEDDING_NORMALIZE,
    LLAMACPP_EMBEDDING_POOLING,
    LLAMACPP_EMBEDDING_QUERY_PREFIX,
    LLAMACPP_EMBEDDING_RUNTIME,
    LLAMACPP_GENERATION_MODELS_DIR,
    LLAMACPP_ADDITIONAL_MODEL_DIRS,
    LLAMACPP_ADDITIONAL_MODEL_FILES,
    SCAN_INSTALLED_MODEL_STORES,
    AUTO_DISCOVER_COMMON_MODELS,
    LLAMACPP_GPU_LAYERS,
    LLAMACPP_MANIFEST,
    LLAMACPP_MAX_TOKENS, REASONING_BUDGET_0256,
    LLAMACPP_RUNTIME,
    LLAMACPP_THREADS,
    LLAMACPP_TIMEOUT,
    LLAMACPP_VERIFY_MANIFEST,
)
from src.routed_llamacpp_backend import RoutedLlamaCppBackend
from src.llamacpp_embedding_backend import LlamaCppEmbeddingBackend


def create_generation_backend():
    if os.environ.get('SLR_RC_API_0287') == '1':
        from src.owned_bonsai_0287 import create_backend
        from src.config import APP_ROOT, DATABASE_ENCRYPTION
        if DATABASE_ENCRYPTION != 'sqlcipher':
            raise RuntimeError('RC richiede SQLCipher')
        return create_backend(APP_ROOT)
    if BACKEND == "llamacpp":
        backend = RoutedLlamaCppBackend(
            LLAMACPP_RUNTIME,
            LLAMACPP_GENERATION_MODELS_DIR,
            timeout=LLAMACPP_TIMEOUT,
            context_size=LLAMACPP_CONTEXT_SIZE,
            threads=LLAMACPP_THREADS,
            gpu_layers=LLAMACPP_GPU_LAYERS,
            max_tokens=LLAMACPP_MAX_TOKENS,
            manifest_path=LLAMACPP_MANIFEST,
            verify_manifest=LLAMACPP_VERIFY_MANIFEST,
            additional_model_dirs=LLAMACPP_ADDITIONAL_MODEL_DIRS,
            additional_model_files=LLAMACPP_ADDITIONAL_MODEL_FILES,
            scan_installed_model_stores=SCAN_INSTALLED_MODEL_STORES,
            auto_discover_common_models=AUTO_DISCOVER_COMMON_MODELS,
            auto_discover_prism=AUTO_DISCOVER_PRISM,
            prism_executable=PRISM_EXECUTABLE,
            prism_sha256=PRISM_SHA256,
            prism_cpu_sha256=PRISM_CPU_SHA256,
            prism_gpu_layers=PRISM_GPU_LAYERS,
            inference_device=INFERENCE_DEVICE,
        )
        if REASONING_BUDGET_0256 is not None:
            from src.native_reasoning_0256 import validate_reasoning_budget
            backend.reasoning_budget_0256 = validate_reasoning_budget(REASONING_BUDGET_0256, LLAMACPP_MAX_TOKENS)
        return backend
    raise ValueError(f"Backend non supportato: {BACKEND}")


def create_embedding_backend():
    if os.environ.get('SLR_RC_API_0287') == '1':
        from pathlib import Path
        from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
        model = Path(os.environ.get('SLR_RC_E5_PATH') or (Path(LLAMACPP_EMBEDDING_MODELS_DIR)/'multilingual-e5-small')).resolve(strict=True)
        if model.name != 'multilingual-e5-small':
            raise ValueError('RC richiede multilingual-e5-small locale')
        return LocalSentenceEmbeddingBackend(model.parent, model.name, device='cpu',batch_size=4,
            query_prefix='query: ',document_prefix='passage: ')
    if EMBEDDING_BACKEND == "none":
        return None
    if EMBEDDING_BACKEND == "llamacpp":
        return LlamaCppEmbeddingBackend(
            LLAMACPP_EMBEDDING_RUNTIME,
            LLAMACPP_EMBEDDING_MODELS_DIR,
            LLAMACPP_EMBEDDING_MODEL,
            timeout=LLAMACPP_TIMEOUT,
            threads=LLAMACPP_THREADS,
            gpu_layers=LLAMACPP_GPU_LAYERS,
            pooling=LLAMACPP_EMBEDDING_POOLING,
            normalize=LLAMACPP_EMBEDDING_NORMALIZE,
            batch_size=LLAMACPP_EMBEDDING_BATCH_SIZE,
            query_prefix=LLAMACPP_EMBEDDING_QUERY_PREFIX,
            document_prefix=LLAMACPP_EMBEDDING_DOCUMENT_PREFIX,
            manifest_path=LLAMACPP_MANIFEST,
            verify_manifest=LLAMACPP_VERIFY_MANIFEST,
        )
    if EMBEDDING_BACKEND == "sentence_transformers":
        from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
        return LocalSentenceEmbeddingBackend(
            LLAMACPP_EMBEDDING_MODELS_DIR, LLAMACPP_EMBEDDING_MODEL,
            batch_size=LLAMACPP_EMBEDDING_BATCH_SIZE,
            query_prefix=LLAMACPP_EMBEDDING_QUERY_PREFIX,
            document_prefix=LLAMACPP_EMBEDDING_DOCUMENT_PREFIX,
        )
    raise ValueError(f"Embedding backend non supportato: {EMBEDDING_BACKEND}")
