import os
from pathlib import Path
import re
from time import perf_counter
from contextlib import closing, nullcontext

from src.backend_factory import create_embedding_backend, create_generation_backend
from src.config import (
    APP_ROOT,
    DB_PATH,
    PDF_FOLDER,
    MAX_CHUNKS_PER_FILE,
    MAX_DOCUMENT_BYTES,
    MAX_EXTRACTED_CHARS,
    MAX_QUESTION_CHARS,
    RECURSIVE_INDEXING,
    REDACT_SENSITIVE_DATA,
    REMEMBER_DOCUMENTS_FOLDER,
    INFERENCE_DEVICE,
    SEMANTIC_MIN_SCORE,
    RANKING_POLICY,
    VAGUE_HYBRID_ENABLED,
    SETTINGS_CONFIG_FILE,
    SETTINGS_FOLDER_FILE,
    SETTINGS_MODEL_FILE,
    SETTINGS_WARNINGS,
)
from src.doctor import build_doctor_report
from src.model_manager import ModelManager
from src.pdf_indexer import FileIndexer, NoExtractableTextError
from src.pdf_watcher import FileWatcher
from src.source_selection import SourceSelection
from src.sqlite_utils import connect_db, DatabaseSecurityError
from src.streaming_process import GenerationCancelled
from src.rag_engine import RAGEngine
from src.entity_retrieval import names_in_chunk
from src.sensitive_data import redact_sensitive_text
from src.settings_loader import save_setting, save_settings_bulk
from src.sqlite_utils import get_database_security_mode
from src.workspace_references import WorkspaceReferences, WorkspaceReferenceError, ensure_origin, atomic_text, relative_to, linklike, INTERNAL, EXTERNAL


class AppController:
    def __init__(self, backend=None, embedding_backend=None, *, db_path=None, documents_folder=None):
        # Only the actual app workspace, never caller-owned test/API databases.
        self.workspace = (WorkspaceReferences.load(APP_ROOT, SETTINGS_CONFIG_FILE)
                          if db_path is None and documents_folder is None else None)
        self._folder_reselection_required = False
        self._document_root_external = False
        self._selection_reindex_required = False
        self.backend = backend or create_generation_backend()
        self.embedding_backend = embedding_backend if embedding_backend is not None else create_embedding_backend()
        self.model_manager = ModelManager(self.backend, SETTINGS_MODEL_FILE, workspace=self.workspace)
        self.db_path = str(Path(db_path).resolve()) if db_path is not None else DB_PATH
        self.documents_folder = str(Path(documents_folder).resolve()) if documents_folder is not None else self._load_documents_folder()
        Path(self.documents_folder).mkdir(parents=True, exist_ok=True)
        self.indexer = FileIndexer(
            db_path=self.db_path,
            root_dir=self.documents_folder,
            max_file_bytes=MAX_DOCUMENT_BYTES,
            max_extracted_chars=MAX_EXTRACTED_CHARS,
            max_chunks_per_file=MAX_CHUNKS_PER_FILE,
        )
        self.indexer.init_db()
        self.indexer.migrate_legacy_absolute_paths()
        self.watcher = FileWatcher(
            self.documents_folder,
            db_path=self.db_path,
            recursive=RECURSIVE_INDEXING,
            structured_chunking=self.indexer.structured_chunking,
        )
        self.source_selection = SourceSelection(self.documents_folder, self.db_path, workspace=self.workspace, external=self._document_root_external)
        self.rag = RAGEngine(
            self.backend,
            db_path=self.db_path,
            embedding_backend=self.embedding_backend,
            semantic_min_score=SEMANTIC_MIN_SCORE,
            source_root=self.documents_folder,
            neural_reranker=None if os.environ.get("SLR_RC_API_0287") == "1" else self._discover_reranker(),
            secondary_embedding_backend=None if os.environ.get("SLR_RC_API_0287") == "1" else self._discover_secondary_embeddings(),
            ranking_policy=RANKING_POLICY,
            vague_hybrid_enabled=VAGUE_HYBRID_ENABLED,
        )
        self.rag.set_model(self.model_manager.get_model())
        self.last_index_errors = []
        self.last_index_profile = {}
        self._embedding_retry_pending = False
        self._last_session_question = ""
        self._last_session_subject = ""
        self.redact_sensitive_data = bool(REDACT_SENSITIVE_DATA)
        if self.workspace is not None:
            self._check_cached_selection()
            self._record_workspace_origin()

    @staticmethod
    def _discover_reranker():
        # A reranker exists only after an explicit, local model installation.
        from src.local_cross_encoder import discover_local_reranker
        from src.config import APP_ROOT
        return discover_local_reranker(APP_ROOT)

    @staticmethod
    def _discover_secondary_embeddings():
        # A second model is optional and never downloaded at application start.
        # On limited hardware the E5 path remains available independently.
        from src.secondary_embeddings import discover_secondary_embeddings
        return discover_secondary_embeddings(APP_ROOT)

    def _default_documents_folder(self):
        if self.workspace is not None:
            # Even the default internal library must not escape via a moved
            # junction/symlink. Invalid defaults block startup, not expand scope.
            return self.workspace.resolve(INTERNAL + 'pdf_docs')
        return PDF_FOLDER

    def _load_documents_folder(self):
        if not REMEMBER_DOCUMENTS_FOLDER:
            return self._default_documents_folder()
        try:
            # New selections persist root identity and mode in one SQLCipher
            # transaction. The historical text file is only a legacy fallback.
            active = SourceSelection.remembered_root(self.db_path) if self.workspace is not None else None
            folder_path = Path(SETTINGS_FOLDER_FILE)
            if active is not None or folder_path.exists():
                saved_folder = active if active is not None else folder_path.read_text(encoding="utf-8").strip()
                if self.workspace is None:
                    return saved_folder or PDF_FOLDER
                if not saved_folder or (active is not None and not saved_folder.startswith((INTERNAL, EXTERNAL))):
                    raise WorkspaceReferenceError('Riferimento documenti non valido')
                resolved = Path(self.workspace.resolve(saved_folder))
                # Untagged legacy external path may belong to a workspace
                # moved before its origin was recorded: explicitly confirm once.
                legacy_external = active is None and not saved_folder.startswith((INTERNAL, EXTERNAL)) and self.workspace.is_external(saved_folder)
                if legacy_external or not resolved.is_absolute() or not resolved.is_dir() or linklike(resolved):
                    raise WorkspaceReferenceError('Cartella documenti da riselezionare')
                self._document_root_external = self.workspace.is_external(saved_folder)
                return str(resolved.resolve(strict=True))
        except DatabaseSecurityError:
            raise
        except (OSError, ValueError, RuntimeError):
            if self.workspace is not None:
                self._folder_reselection_required = True
        return self._default_documents_folder()

    def _record_workspace_origin(self):
        if self.workspace is not None and not self.workspace.recorded:
            refs = ensure_origin(APP_ROOT, SETTINGS_CONFIG_FILE)
            self.workspace.recorded = refs.recorded

    def _check_cached_selection(self):
        mode, entries = self.source_selection.get_selection()
        allowed = self.source_selection.predicate_snapshot(mode, entries)
        # Never expose stale cached chunks on a blocked/changed source selection.
        # Retrieval and evidence checking themselves are unchanged.
        try:
            self._selection_reindex_required = self.source_selection.needs_reselection or any(
                not allowed(self.rag.source_root / Path(source))
                for source in {c['source_file'] for c in self.rag.chunks})
        except (ValueError, OSError, RuntimeError):
            self._selection_reindex_required = True

    def _require_sources(self, *, indexing=False):
        if self.workspace is None:
            return
        if self._folder_reselection_required:
            raise ValueError('Riselezionare esplicitamente la cartella documenti nel pannello Fonti.')
        if self.source_selection.needs_reselection:
            raise ValueError('Riselezionare esplicitamente le fonti nel pannello Fonti.')
        if not indexing and self._selection_reindex_required:
            raise ValueError('Selezione cambiata: indicizzare nuovamente prima di consultare i documenti.')

    def _prepare_explicit_source_choice(self):
        if self.workspace is None:
            return
        if self._folder_reselection_required:
            raise ValueError('Riselezionare prima la cartella documenti.')
        self.source_selection.get_selection()
        if self.source_selection.needs_reselection:
            # Clear only derived index, not originals/config/selections. If
            # interrupted here the old selection still fails closed on reopen.
            self.indexer.clear_db(include_file_state=True)
            self.rag.refresh_index(sync_embeddings=False)
            self._selection_reindex_required = True

    def get_models(self):
        return self.model_manager.list_models()

    def get_model_entries(self):
        if hasattr(self.backend, "model_entries"):
            return self.backend.model_entries()
        return [{"id": m, "label": m, "source": "Backend"} for m in self.get_models()]

    def add_model_directory(self, folder):
        if not hasattr(self.backend, "add_model_directory"):
            raise RuntimeError("Questo backend non supporta cartelle esterne")
        candidate = Path(folder).expanduser()
        if candidate.is_symlink() or not candidate.is_dir():
            raise ValueError("Cartella modelli inesistente o collegamento non autorizzato")
        resolved = str(candidate.resolve(strict=True))
        directories = [str(Path(p).resolve()) for p in self.backend.additional_model_dirs]
        if resolved not in directories:
            directories.append(resolved)
        # Persist only after the backend validates the path; no GGUF is copied.
        self.backend.add_model_directory(resolved)
        save_setting(SETTINGS_CONFIG_FILE, "generation_model_directories", directories)
        return len(self.get_models())

    def import_existing_local_archive(self):
        """User-authorized read-only import of local GGUF manifest blobs.

        No daemon, network request or model copy. On a clean computer with no
        compatible archive, this is a no-op and does not change settings.
        """
        if not hasattr(self.backend, "scan_installed_model_stores"):
            raise RuntimeError("Il backend non supporta archivi GGUF locali")
        previous = bool(self.backend.scan_installed_model_stores)
        self.backend.scan_installed_model_stores = True
        try:
            entries = self.get_model_entries()
            imported = sum(e.get("source") == "Archivio locale" for e in entries)
            if imported:
                save_setting(SETTINGS_CONFIG_FILE, "scan_installed_model_stores", True)
            else:
                self.backend.scan_installed_model_stores = previous
                self.get_model_entries()  # Restore the previous catalog on a no-op.
            return imported
        except Exception:
            self.backend.scan_installed_model_stores = previous
            raise

    def add_model_file(self, file_path):
        """Register a single GGUF selected by the user without moving or copying it."""
        if not hasattr(self.backend, "add_model_file"):
            raise RuntimeError("Questo backend non supporta file GGUF singoli")
        identifier = self.backend.add_model_file(file_path)
        save_setting(SETTINGS_CONFIG_FILE, "generation_model_files",
                     [str(path) for path in self.backend.additional_model_files])
        return identifier

    def get_selected_model(self):
        return self.model_manager.get_model()

    def get_documents_folder(self):
        return self.documents_folder

    def get_retrieval_mode(self):
        mode = self.rag.last_retrieval_mode
        # Before the first query the UI should show the available default.
        if mode == "BM25" and self.embedding_backend is None:
            return "BM25 lessicale"
        if mode == "BM25" and self.embedding_backend:
            return "ibrido BM25 + semantico (disponibile)"
        return mode

    def get_last_retrieval_warning(self):
        return self.rag.last_retrieval_warning

    def get_document_memory_status(self):
        """Read-only, sanitized status from the last adaptive query."""
        return dict(self.rag.last_document_memory_status)

    def get_app_version(self):
        try:
            base = (Path(APP_ROOT) / "VERSION").read_text(encoding="utf-8").strip()
            patch_file = Path(APP_ROOT) / "PATCH_LEVEL"
            patch = patch_file.read_text(encoding="utf-8").strip() if patch_file.is_file() else ""
            return f"{base} · patch {patch}" if patch else base
        except OSError:
            return "sconosciuta"

    def get_backend_name(self):
        return type(self.backend).__name__

    def get_database_security_mode(self):
        return get_database_security_mode()

    def get_settings_warnings(self):
        warnings = list(SETTINGS_WARNINGS)
        if self._folder_reselection_required:
            warnings.append('Cartella documenti non recuperabile: sceglierla nuovamente nel pannello Fonti.')
        if self.source_selection.needs_reselection:
            warnings.append('Fonti ambigue o mancanti: riselezionare esplicitamente le fonti e indicizzare.')
        elif self._selection_reindex_required:
            warnings.append('Indice non coerente con le fonti selezionate: indicizzare nuovamente.')
        if self.model_manager.needs_reselection:
            warnings.append('Modello memorizzato non recuperabile: sceglierlo nuovamente.')
        return warnings

    def is_sensitive_data_redaction_enabled(self):
        return bool(self.redact_sensitive_data)

    def set_sensitive_data_redaction(self, enabled):
        enabled = bool(enabled)
        save_setting(SETTINGS_CONFIG_FILE, "redact_sensitive_data", enabled)
        self.redact_sensitive_data = enabled

    def redact_for_display(self, value):
        text = str(value)
        if not self.redact_sensitive_data:
            return text
        # Exact known roots are removed before generic pattern matching so paths
        # containing spaces cannot leak partially.
        known_roots = {str(Path(APP_ROOT).resolve()), str(Path(self.documents_folder).resolve())}
        for root in sorted((item for item in known_roots if item), key=len, reverse=True):
            text = text.replace(root, "[PERCORSO]")
            text = text.replace(root.replace("\\", "/"), "[PERCORSO]")
        return redact_sensitive_text(text)

    def verify_generated_quotations(self, text, chunks):
        from src.answer_quote_validation import sanitize_answer_quotes
        return sanitize_answer_quotes(text, chunks, self.rag._resolve_source_path)

    def get_verified_evidence(self, chunks, *, query='', max_quotes=5,
                              cited_refs=None, cited_only=False):
        return self.rag.verified_evidence(chunks, query=query, max_quotes=max_quotes,
                                          redact_sensitive=self.redact_sensitive_data,
                                          cited_refs=cited_refs, cited_only=cited_only)

    def build_source_links(self, chunks):
        return self.rag.build_source_links(chunks, redact_sensitive=self.redact_sensitive_data)

    def authorize_source_open(self, uri: str):
        """Explicit opt-in file opening; no path returned while redaction is on."""
        if self.redact_sensitive_data:
            raise PermissionError("Disattiva prima la censura per aprire le fonti")
        return self.rag.authorize_source_uri(uri)

    def get_semantic_status(self):
        """No network, no model initialization and no user paths in status."""
        configured = self.embedding_backend is not None
        return {
            "configured": configured,
            "engine": type(self.embedding_backend).__name__ if configured else "nessuno",
            "model_name": Path(getattr(self.embedding_backend, "model", "")).name if configured else "",
            "neural_reranker_active": self.rag.neural_reranker is not None,
            "neural_reranker_name": ("BGE-reranker-v2-m3" if self.rag.neural_reranker else "nessuno"),
        }

    def configure_local_semantic_model(self, folder, *, profile="e5"):
        """Opt-in offline CPU embeddings. Model must already be in models/embedding."""
        import importlib.util
        from src.config import LLAMACPP_EMBEDDING_MODELS_DIR
        from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
        from src.vector_store import SQLiteVectorStore
        from src.document_memory import DocumentMemoryIndex
        if profile not in {"e5", "generic", "qwen3"}:
            raise ValueError("Profilo modello embedding non supportato")
        if importlib.util.find_spec("sentence_transformers") is None:
            raise RuntimeError("Installa prima requirements-semantic.txt nell'ambiente virtuale")
        prefixes = {
            "e5": ("query: ", "passage: "),
            "generic": ("", ""),
            "qwen3": ("Instruct: Given a search query, retrieve relevant passages.\nQuery: ", ""),
        }
        query_prefix, document_prefix = prefixes[profile]
        root = Path(LLAMACPP_EMBEDDING_MODELS_DIR).resolve()
        candidate = LocalSentenceEmbeddingBackend(
            root, str(folder), query_prefix=query_prefix, document_prefix=document_prefix)
        _ = candidate.identity  # Fail before persisting if outside root/missing/unsafe.
        relative_model = str(candidate._resolve().relative_to(root))
        save_settings_bulk(SETTINGS_CONFIG_FILE, {
            "embedding_backend": "sentence_transformers",
            "embedding_model": relative_model,
            "embedding_query_prefix": query_prefix,
            "embedding_document_prefix": document_prefix,
        })
        self.embedding_backend = candidate
        self.rag.embedding_backend = candidate
        self.rag.vector_store = SQLiteVectorStore(self.db_path)
        # The RAG engine may have started in lexical-only mode, in which case
        # document_memory was None. Initialize all dependent indexes together
        # when the user activates E5 through the live GUI.
        self.rag.document_memory = DocumentMemoryIndex(self.db_path)
        self.rag.refresh_index(sync_embeddings=False)
        return self.get_semantic_status()

    def search_sources(self, question, *, semantic_only=False, limit=None,
                       breadth="balanced", rerank_with_ai=False, cancel_event=None):
        question = str(question).strip()
        if not question:
            return []
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"Domanda troppo lunga: massimo {MAX_QUESTION_CHARS} caratteri")
        self._require_sources()
        if semantic_only:
            if breadth == "auto":
                return self.rag.retrieve(
                    question, purpose="discovery", limit=10 if limit is None else limit,
                    rerank_with_ai=bool(rerank_with_ai), cancel_event=cancel_event)
            # Legacy explicit-mode API retained for existing automated tests.
            return self.rag.search_similar(question, limit=5 if limit is None else limit,
                                           breadth=breadth, rerank_with_ai=bool(rerank_with_ai),
                                           cancel_event=cancel_event)
        chunks = self.rag.retrieve(question, cancel_event=cancel_event)
        if not chunks or not self.rag.has_enough_evidence(question, chunks):
            return []
        return chunks

    def get_search_clarification(self, question, hits):
        """Optional non-blocking search hint; never includes document data."""
        from src.clarification_policy import suggest_clarification
        return suggest_clarification(question, hits)

    def get_ranking_policy(self):
        return self.rag.ranking_policy

    def set_ranking_policy(self, policy):
        if policy not in ("neural_only", "m3_first", "ensemble_rrf"):
            raise ValueError("Politica di ranking sconosciuta")
        save_setting(SETTINGS_CONFIG_FILE, "ranking_policy", policy)
        self.rag.ranking_policy = policy

    def get_vague_hybrid_enabled(self):
        return self.rag.vague_hybrid_enabled

    def set_vague_hybrid_enabled(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Modalità ibrida non valida")
        save_setting(SETTINGS_CONFIG_FILE, "vague_hybrid_enabled", enabled)
        self.rag.vague_hybrid_enabled = enabled

    def get_rerank_diagnostics(self):
        return dict(self.rag.last_rerank_diagnostics)

    def get_diagnostics(self):
        return build_doctor_report(Path(SETTINGS_CONFIG_FILE).resolve().parent, settings_path=SETTINGS_CONFIG_FILE)

    def configure_prism_executable(self, executable):
        """Authorize and pin an already-installed PrismML CLI, without downloading it."""
        if not hasattr(self.backend, "configure_prism"):
            raise RuntimeError("Backend attuale senza supporto PrismML")
        digest = self.backend.configure_prism(executable)
        save_setting(SETTINGS_CONFIG_FILE, "prism_executable", self.backend.prism_executable)
        save_setting(SETTINGS_CONFIG_FILE, "prism_sha256", digest)
        save_setting(SETTINGS_CONFIG_FILE, "prism_cpu_sha256", self.backend.prism_cpu_sha256)
        return digest

    def selected_runtime_name(self):
        if hasattr(self.backend, "selected_runtime"):
            return self.backend.selected_runtime(self.get_selected_model())
        return "llama.cpp"

    def get_execution_device(self):
        return getattr(self.backend, "inference_device", INFERENCE_DEVICE)

    def set_execution_device(self, mode):
        # Persist only valid explicit selections, never hardware paths or prompts.
        if mode not in {"auto", "gpu", "cpu"}:
            raise ValueError("Modalita' esecuzione non supportata")
        if not hasattr(self.backend, "set_execution_device"):
            raise RuntimeError("Il backend corrente non supporta la selezione CPU/GPU")
        self.backend.set_execution_device(mode)
        save_setting(SETTINGS_CONFIG_FILE, "inference_device", mode)

    def get_last_execution_device(self):
        return getattr(self.backend, "last_device", "non avviato")

    def get_prism_status(self):
        if hasattr(self.backend, "prism_status"):
            status = self.backend.prism_status()
            return {"found": status["found"], "pinned": status["pinned"]}
        return {"found": False, "pinned": False}

    def get_setup_issues(self):
        issues = []
        if self.get_database_security_mode() != "sqlcipher":
            issues.append("Database SQLite plaintext attivo: usare solo dati sintetici/non sensibili oppure configurare SQLCipher.")
        blocker = self.generation_blocker()
        if blocker:
            issues.append(blocker)
        if self.embedding_backend is not None:
            emb_executable = getattr(self.embedding_backend, "executable", None)
            if emb_executable is not None and not Path(emb_executable).is_file():
                issues.append("Runtime embedding locale mancante")
            emb_model = getattr(self.embedding_backend, "model", None)
            if not emb_model:
                issues.append("Embedding backend attivo ma modello embedding non configurato")
        return issues

    def generation_blocker(self):
        """Check the currently selected model's runtime; no spawning or downloads."""
        if self.workspace is not None:
            reason = self.source_reselection_message()
            if reason:
                return reason
        models = self.get_models()
        if not models:
            return "Nessun modello generativo GGUF trovato"
        selected = self.get_selected_model()
        if self.model_manager.needs_reselection:
            return 'Selezionare nuovamente il modello locale.'
        if hasattr(self.backend, "generation_blocker"):
            return self.backend.generation_blocker(selected)
        executable = getattr(self.backend, "executable", None)
        if executable is not None and not Path(executable).is_file():
            return "Runtime llama.cpp non installato: la ricerca fonti funziona comunque"
        if bool(getattr(self.backend, "verify_manifest", False)):
            manifest = getattr(self.backend, "manifest_path", None)
            if manifest is None or not Path(manifest).is_file():
                return "Manifest del runtime mancante: prepara un runtime verificato"
        return None

    def can_ask(self):
        return self.generation_blocker() is None

    def get_last_index_errors(self):
        return list(self.last_index_errors)

    def get_unsearchable_files(self):
        return self.watcher.unsearchable_files()

    def clear_local_index(self):
        self._last_session_question = ""
        self._last_session_subject = ""
        self.indexer.clear_db(include_file_state=True, vacuum=True)
        self.rag.refresh_index(sync_embeddings=False)
        self.last_index_errors = []
        if self.workspace is not None:
            self._check_cached_selection()

    def set_documents_folder(self, folder_path):
        self._last_session_question = ""
        self._last_session_subject = ""
        chosen = Path(folder_path).expanduser()
        if not chosen.is_dir() or linklike(chosen):
            raise ValueError("La cartella documenti scelta non esiste")
        folder_path = str(chosen.resolve(strict=True))
        if self.workspace is not None:
            self.workspace.encode(folder_path)  # validate before changing index or settings
        old_mode, _ = self.source_selection.get_selection()
        require_explicit = self.workspace is not None and (old_mode == 'selected' or self._folder_reselection_required)
        if self.workspace is not None:
            # A failed explicit folder change cannot expose a partially switched
            # in-memory library. Restart or explicitly select again.
            self._folder_reselection_required = True
            self._selection_reindex_required = True
        self.documents_folder = folder_path
        self.indexer.init_db()
        self.indexer.clear_db()
        self.indexer.set_root_dir(folder_path)
        self.watcher.set_folder(folder_path, clear_state=True)
        self._document_root_external = self.workspace is not None and relative_to(Path(folder_path), self.workspace.root) is None
        self.source_selection.set_root(folder_path, external=self._document_root_external, require_explicit=require_explicit)
        self.rag.set_source_root(folder_path)
        # In a portable workspace the active root and authorization mode were
        # committed together by SourceSelection.set_root. Do not separately
        # rewrite selected_folder.txt: a crash cannot split the two settings.
        if self.workspace is None:
            settings_folder = Path(SETTINGS_FOLDER_FILE)
            if REMEMBER_DOCUMENTS_FOLDER:
                atomic_text(settings_folder, folder_path)
            else:
                try:
                    settings_folder.unlink(missing_ok=True)
                except OSError:
                    pass
        self.rag.refresh_index()
        self._record_workspace_origin()
        self._folder_reselection_required = False
        if self.workspace is not None:
            self._check_cached_selection()

    def set_model(self, model):
        self.model_manager.set_model(model)
        self.rag.set_model(model)

    def update_db(self, progress=None, *, cancel_event=None):
        """Incremental indexing with explicit phase timings for real-world profiling.

        An unchanged corpus must not reload the lexical index or start an
        embedding model. Individual file updates remain transactional.
        """
        start = perf_counter()
        self.last_index_profile = {}
        self.last_index_errors = []
        def cancelled():
            return cancel_event is not None and cancel_event.is_set()
        if cancelled():
            raise GenerationCancelled()
        # Snapshot the selection once: no SQLCipher query for each file.
        mode, selections = self.source_selection.get_selection()
        self._require_sources(indexing=True)
        self.watcher.path_allowed = self.source_selection.predicate_snapshot(mode, selections)
        self.watcher.source_entries = self.source_selection.scan_entries(mode, selections)
        changes = self.watcher.scan(**({"cancel_event": cancel_event} if cancel_event is not None else {}))
        if progress is not None:
            progress(0, len(changes), "estrazione")
        scan_seconds = perf_counter() - start
        processed = []
        index_dirty = False
        extract_start = perf_counter()
        # Reuse one SQLCipher connection for the complete batch. Opening and
        # unlocking an encrypted DB once PER FILE is costly for large libraries.
        resource = closing(connect_db(self.db_path)) if changes else nullcontext(None)
        with resource as connection:
            for i, (change, file) in enumerate(changes, 1):
                if cancelled():
                    break
                # The file transaction can commit before mark_processed fails.
                # Refresh memory even if watcher metadata was not saved.
                try:
                    if change in ("new", "modified"):
                        try:
                            version = self.indexer.index_file(file, connection=connection)
                        except NoExtractableTextError as exc:
                            self.indexer.remove_file(file, connection=connection)
                            index_dirty = True
                            self.watcher.mark_processed(file, expected=exc.version,
                                                       status="no_text", connection=connection)
                            self.last_index_errors.append((str(file), str(exc)))
                            processed.append(("no_text", str(file)))
                            continue
                        index_dirty = True
                        self.watcher.mark_processed(file, expected=version, connection=connection)
                    elif change == "deleted":
                        self.indexer.remove_file(file, connection=connection)
                        index_dirty = True
                        self.watcher.mark_deleted(file, connection=connection)
                    processed.append((change, str(file)))
                except DatabaseSecurityError:
                    raise
                except GenerationCancelled:
                    if cancel_event is None or not cancelled():
                        raise
                    break
                except Exception as exc:
                    self.last_index_errors.append((str(file), str(exc)))
                finally:
                    if progress is not None and (i == 1 or i == len(changes) or i % 25 == 0):
                        progress(i, len(changes), "estrazione")
        extraction_seconds = perf_counter() - extract_start

        # Preserve the existing searchable index when nothing changed.
        # Failed changes remain retryable via FileWatcher on the next run.
        refresh_seconds = 0.0
        embedding_seconds = 0.0
        if index_dirty:
            if progress is not None:
                progress(len(changes), len(changes), "ricostruzione indice")
            refresh_start = perf_counter()
            self.rag.refresh_index(sync_embeddings=False)
            refresh_seconds = perf_counter() - refresh_start
        # Retry an earlier failed sync even when the originals are unchanged.
        # Ordinary no-op updates must not start an embedding model.
        # After reopening, the file watcher may be clean even if the previous
        # process stopped between indexing text and committing vectors. The
        # existing store compares IDs, hashes and model identity, so complete
        # vectors are reused without invoking the embedding model.
        reopened_pending = (getattr(self.rag, "audit_0224", False) is True
                            and self.rag._embeddings_synced is False
                            and bool(self.rag.chunks))
        if cancelled():
            if self.embedding_backend and index_dirty:
                self._embedding_retry_pending = True
            raise GenerationCancelled()
        precompute = (getattr(self.rag, "precompute_0239", False) is True or
                      getattr(self.rag, "contextual_0240", False) is True or
                      getattr(self.rag, "contextual_0241", False) is True or
                      ((getattr(self.rag, "fact_entity_0244", False) is True or
                        getattr(self.rag, "doc2query_0245", False) is True) and
                       getattr(self.rag, "audit_0224", False) is True))
        if self.embedding_backend and (index_dirty or getattr(self, "_embedding_retry_pending", False) or reopened_pending or precompute):
            if progress is not None and not precompute:
                progress(0, len(self.rag.chunks), "embedding")
            embedding_start = perf_counter()
            try:
                kwargs = {}
                if cancel_event is not None:
                    kwargs["cancel_event"] = cancel_event
                if precompute:
                    self.rag.prepare_representations(progress=progress, **kwargs)
                else:
                    if progress is not None:
                        kwargs["progress"] = lambda done, total: progress(done, total, "embedding")
                    self.rag.ensure_embeddings(**kwargs)
                self._embedding_retry_pending = False
            except (GenerationCancelled, DatabaseSecurityError):
                self._embedding_retry_pending = True
                raise
            except Exception as exc:
                self._embedding_retry_pending = True
                self.last_index_errors.append(("embedding", str(exc)))
            embedding_seconds = perf_counter() - embedding_start
        if (not self.embedding_backend and getattr(self.rag, "fact_entity_0244", False) is True
                and getattr(self.rag, "audit_0224", False) is True):
            try:
                self.rag.ensure_fact_entity_index(cancel_event=cancel_event,
                    progress=(lambda done, total: progress(done, total, "indice fatti ed entità")) if progress is not None else None)
            except (GenerationCancelled, DatabaseSecurityError):
                raise
            except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
                self.last_index_errors.append(("indice fatti ed entità", str(exc)))
        if (not self.embedding_backend and getattr(self.rag, "doc2query_0245", False) is True
                and getattr(self.rag, "audit_0224", False) is True):
            try:
                self.rag.ensure_doc2query_index(cancel_event=cancel_event,
                    progress=(lambda done, total: progress(done, total, "indice domande")) if progress is not None else None)
            except (GenerationCancelled, DatabaseSecurityError):
                raise
            except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
                self.last_index_errors.append(("indice domande", str(exc)))
        self.last_index_profile = {
            "scanned_changes": len(changes),
            "processed": len(processed),
            "errors": len(self.last_index_errors),
            "scan_seconds": round(scan_seconds, 4),
            "extraction_seconds": round(extraction_seconds, 4),
            "refresh_seconds": round(refresh_seconds, 4),
            "embedding_seconds": round(embedding_seconds, 4),
            "total_seconds": round(perf_counter() - start, 4),
        }
        if cancelled():
            raise GenerationCancelled()
        if self.workspace is not None:
            self._check_cached_selection()
        return processed

    def get_last_index_profile(self):
        return dict(self.last_index_profile)

    def get_selected_document_sources(self):
        if self._folder_reselection_required:
            return 'selected', []
        return self.source_selection.get_selection()

    def source_reselection_message(self):
        if self._folder_reselection_required:
            return 'Riselezionare la cartella documenti.'
        if self.source_selection.needs_reselection:
            return 'Fonti non recuperabili: selezionarle esplicitamente.'
        if self._selection_reindex_required:
            return 'Indice non coerente: indicizzare nuovamente (se necessario, azzerare il solo indice).'
        return ''

    def add_document_source(self, path):
        if self.workspace is not None:
            candidate = self.source_selection._authorized(path)
            if candidate == self.source_selection.root:
                raise ValueError('Usare il comando esplicito Tutti i documenti.')
        self._prepare_explicit_source_choice()
        result = self.source_selection.add(path)
        if self.workspace is not None:
            self._check_cached_selection()
        return result

    def remove_document_source(self, relative_path):
        result = self.source_selection.remove(relative_path)
        if self.workspace is not None:
            self._check_cached_selection()
        return result

    def use_all_document_sources(self):
        self._prepare_explicit_source_choice()
        result = self.source_selection.use_all()
        if self.workspace is not None:
            self._check_cached_selection()
        return result


    @staticmethod
    def _looks_like_followup(question):
        return len(question) <= 160 and bool(re.search(
            r"^(?:e\s+|e\s+invece|invece|ma\s+|quella?\s+|quello\s+|"
            r"che\s+|quanto\s+|quanta\s+|quando\s+|dove\s+|"
            r"come\s+|il\s+suo|la\s+sua|su\s+quest[oa])\b", question, re.IGNORECASE))

    def _lookup_query(self, question):
        if not self._last_session_question or not self._looks_like_followup(question):
            return question
        if getattr(self.rag, 'audit_0223', False):
            # Independent naming questions and explicitly named subjects must
            # not inherit a stale previous project from the conversation.
            if re.search(r'^\s*come\s+si\s+chiam', question, re.I) or self.rag.project_index.query_names(question):
                return question
            if self._last_session_subject and re.search(r'(?<!\w)' + re.escape(self._last_session_subject) + r'(?!\w)', question, re.I):
                return question
        subject = self._last_session_subject or self._last_session_question[:180]
        return question + " (riferimento precedente: " + subject + ")"

    def _remember_success(self, question, chunks):
        if not chunks:
            return
        subject = next((c["project_match_name"] for c in chunks if c.get("project_match_name")), None)
        if not subject:
            for chunk in chunks[:2]:
                names = sorted(names_in_chunk(chunk["text"], chunk["source_file"]))
                if names:
                    subject = names[0]
                    break
        self._last_session_subject = subject or ""
        self._last_session_question = question[:500]

    def ask(self, question):
        question = str(question).strip()
        if not question:
            return "Non ho informazioni sufficienti", []
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"Domanda troppo lunga: massimo {MAX_QUESTION_CHARS} caratteri")
        self._require_sources()
        if self.model_manager.needs_reselection:
            raise ValueError('Selezionare nuovamente il modello locale.')
        answer, chunks = self.rag.answer(question, search_query=self._lookup_query(question))
        self._remember_success(question, chunks)
        return answer, chunks

    def ask_stream(self, question, on_delta, cancel_event, on_reset=None):
        question = str(question).strip()
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError(f"Domanda troppo lunga: massimo {MAX_QUESTION_CHARS} caratteri")
        if not question:
            return "Non ho informazioni sufficienti", []
        self._require_sources()
        if self.model_manager.needs_reselection:
            raise ValueError('Selezionare nuovamente il modello locale.')
        answer, chunks = self.rag.answer_stream(question, on_delta, cancel_event, on_reset,
                                               search_query=self._lookup_query(question))
        if cancel_event.is_set():
            from src.streaming_process import GenerationCancelled
            raise GenerationCancelled()
        self._remember_success(question, chunks)
        return answer, chunks

    def get_source_cards(self, chunks):
        return self.rag.build_source_data(chunks, redact_sensitive=self.redact_sensitive_data)
