import sys
from pathlib import Path

from src.settings_loader import load_settings


MODEL = ""  # GGUF locale selezionato dinamicamente da ModelManager


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = app_root()
SETTINGS_CONFIG_FILE = str(APP_ROOT / "settings.json")
LOCAL_SETTINGS, SETTINGS_WARNINGS = load_settings(SETTINGS_CONFIG_FILE)

PDF_FOLDER = str(APP_ROOT / "pdf_docs")
DB_PATH = str(APP_ROOT / "knowledge.db")
TOP_K = LOCAL_SETTINGS["top_k"]
SETTINGS_MODEL_FILE = str(APP_ROOT / "selected_model.txt")
SETTINGS_FOLDER_FILE = str(APP_ROOT / "selected_folder.txt")

LLAMACPP_RUNTIME = str(APP_ROOT / "runtime" / ("llama-cli.exe" if sys.platform.startswith("win") else "llama-cli"))
MODELS_ROOT = APP_ROOT / "models"
LLAMACPP_GENERATION_MODELS_DIR = str(MODELS_ROOT / "generation")
LLAMACPP_ADDITIONAL_MODEL_DIRS = LOCAL_SETTINGS["generation_model_directories"]
LLAMACPP_ADDITIONAL_MODEL_FILES = LOCAL_SETTINGS["generation_model_files"]
SCAN_INSTALLED_MODEL_STORES = LOCAL_SETTINGS["scan_installed_model_stores"]
AUTO_DISCOVER_COMMON_MODELS = LOCAL_SETTINGS["auto_discover_common_models"]
AUTO_DISCOVER_PRISM = LOCAL_SETTINGS["auto_discover_prism"]
PRISM_EXECUTABLE = LOCAL_SETTINGS["prism_executable"]
if PRISM_EXECUTABLE and not Path(PRISM_EXECUTABLE).is_absolute():
    PRISM_EXECUTABLE = str(APP_ROOT / PRISM_EXECUTABLE)
PRISM_SHA256 = LOCAL_SETTINGS["prism_sha256"]
PRISM_CPU_SHA256 = LOCAL_SETTINGS["prism_cpu_sha256"]
PRISM_GPU_LAYERS = LOCAL_SETTINGS["prism_gpu_layers"]
INFERENCE_DEVICE = LOCAL_SETTINGS["inference_device"]
LLAMACPP_EMBEDDING_MODELS_DIR = str(MODELS_ROOT / "embedding")
BACKEND = LOCAL_SETTINGS["backend"]
DATABASE_ENCRYPTION = LOCAL_SETTINGS["database_encryption"]
REMEMBER_DOCUMENTS_FOLDER = LOCAL_SETTINGS["remember_documents_folder"]
REDACT_SENSITIVE_DATA = LOCAL_SETTINGS["redact_sensitive_data"]
LLAMACPP_CONTEXT_SIZE = LOCAL_SETTINGS["llamacpp_context_size"]
LLAMACPP_THREADS = LOCAL_SETTINGS["llamacpp_threads"]
LLAMACPP_GPU_LAYERS = LOCAL_SETTINGS["llamacpp_gpu_layers"]
LLAMACPP_MAX_TOKENS = LOCAL_SETTINGS["llamacpp_max_tokens"]
REASONING_BUDGET_0256 = LOCAL_SETTINGS["reasoning_budget_0256"]
LLAMACPP_TIMEOUT = LOCAL_SETTINGS["llamacpp_timeout"]
LLAMACPP_MANIFEST = str(APP_ROOT / "runtime" / "runtime-manifest.json")
LLAMACPP_VERIFY_MANIFEST = LOCAL_SETTINGS["verify_runtime_manifest"]

EMBEDDING_BACKEND = LOCAL_SETTINGS["embedding_backend"]
LLAMACPP_EMBEDDING_RUNTIME = str(APP_ROOT / "runtime" / ("llama-embedding.exe" if sys.platform.startswith("win") else "llama-embedding"))
LLAMACPP_EMBEDDING_MODEL = LOCAL_SETTINGS["embedding_model"]
LLAMACPP_EMBEDDING_POOLING = LOCAL_SETTINGS["embedding_pooling"]
LLAMACPP_EMBEDDING_NORMALIZE = LOCAL_SETTINGS["embedding_normalize"]
LLAMACPP_EMBEDDING_BATCH_SIZE = LOCAL_SETTINGS["embedding_batch_size"]
LLAMACPP_EMBEDDING_QUERY_PREFIX = LOCAL_SETTINGS["embedding_query_prefix"]
LLAMACPP_EMBEDDING_DOCUMENT_PREFIX = LOCAL_SETTINGS["embedding_document_prefix"]
SEMANTIC_MIN_SCORE = float(LOCAL_SETTINGS["semantic_min_score"])
RANKING_POLICY = LOCAL_SETTINGS["ranking_policy"]
VAGUE_HYBRID_ENABLED = LOCAL_SETTINGS["vague_hybrid_enabled"]
RECURSIVE_INDEXING = LOCAL_SETTINGS["recursive_indexing"]

MAX_DOCUMENT_BYTES = int(LOCAL_SETTINGS["max_document_mb"]) * 1024 * 1024
MAX_EXTRACTED_CHARS = int(LOCAL_SETTINGS["max_extracted_chars"])
MAX_CHUNKS_PER_FILE = int(LOCAL_SETTINGS["max_chunks_per_file"])
MAX_QUESTION_CHARS = int(LOCAL_SETTINGS["max_question_chars"])
