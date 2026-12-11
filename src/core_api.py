"""Versioned, local in-process API: the GUI knows this contract, never the RAG internals.

No HTTP server, sockets, cloud calls, filesystem changes, or Qt dependency here.
This can later be implemented by another transport without changing the views.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from time import monotonic
from typing import Callable, Protocol, runtime_checkable

API_VERSION = "1.0"


@dataclass(frozen=True)
class AnswerMetrics:
    elapsed_s: float
    time_to_first_output_s: float | None
    output_chars: int
    interrupted: bool = False


@dataclass(frozen=True)
class AnswerResult:
    text: str
    sources: list
    metrics: AnswerMetrics


@dataclass(frozen=True)
class SourceCard:
    label: str
    excerpt: str
    reference: str  # page/chunk and a grounded retrieval score, never a claim of probability
    uri: str | None = None


@runtime_checkable
class CoreContract(Protocol):
    """Minimal asynchronous-generation boundary for interchangeable frontends."""
    def ask_stream(self, question: str, on_delta: Callable[[str], None],
                   cancel_event: Event, on_reset: Callable[[], None] | None = None) -> AnswerResult: ...
    def search_sources(self, question: str) -> list: ...
    def update_db(self) -> list: ...


class CoreAPI:
    """Presentation-facing facade over AppController; strictly no Qt imports."""
    version = API_VERSION

    def __init__(self, controller):
        self._controller = controller

    def ask_stream(self, question, on_delta, cancel_event, on_reset=None):
        started = monotonic()
        first = None
        total_chars = 0

        def emit(text):
            nonlocal first, total_chars
            if cancel_event.is_set():
                from src.streaming_process import GenerationCancelled
                raise GenerationCancelled()
            value = str(text)
            if value:
                if first is None:
                    first = monotonic() - started
                total_chars += len(value)
                on_delta(value)

        def reset():
            nonlocal first, total_chars
            first = None
            total_chars = 0
            if on_reset:
                on_reset()

        if hasattr(self._controller, "ask_stream"):
            response, chunks = self._controller.ask_stream(question, emit, cancel_event, reset)
        else:  # minimal old test/backend compatibility
            if cancel_event.is_set():
                from src.streaming_process import GenerationCancelled
                raise GenerationCancelled()
            response, chunks = self._controller.ask(question)
            emit(response)
        if cancel_event.is_set():
            from src.streaming_process import GenerationCancelled
            raise GenerationCancelled()
        return AnswerResult(str(response), list(chunks),
                            AnswerMetrics(round(monotonic() - started, 3),
                                          None if first is None else round(first, 3), total_chars))

    # Explicit commands/queries exposed to frontends. No implicit __getattr__
    # proxy: adding a GUI feature requires a deliberate API contract update.
    def get_app_version(self):
        method = getattr(self._controller, "get_app_version", None)
        return method() if method else "sconosciuta"

    def get_backend_name(self, *args, **kwargs):
        return self._controller.get_backend_name(*args, **kwargs)

    def get_retrieval_mode(self, *args, **kwargs):
        return self._controller.get_retrieval_mode(*args, **kwargs)

    def get_last_retrieval_warning(self):
        getter = getattr(self._controller, "get_last_retrieval_warning", None)
        return getter() if getter else ""

    def get_document_memory_status(self):
        getter = getattr(self._controller, "get_document_memory_status", None)
        return getter() if getter else {"state": "non_eseguita", "phase": "", "reason": ""}

    def get_database_security_mode(self, *args, **kwargs):
        return self._controller.get_database_security_mode(*args, **kwargs)

    def get_settings_warnings(self, *args, **kwargs):
        return self._controller.get_settings_warnings(*args, **kwargs)

    def get_setup_issues(self, *args, **kwargs):
        return self._controller.get_setup_issues(*args, **kwargs)

    def get_documents_folder(self, *args, **kwargs):
        return self._controller.get_documents_folder(*args, **kwargs)

    def get_selected_model(self, *args, **kwargs):
        return self._controller.get_selected_model(*args, **kwargs)

    def get_model_entries(self, *args, **kwargs):
        return self._controller.get_model_entries(*args, **kwargs)

    def get_models(self, *args, **kwargs):
        return self._controller.get_models(*args, **kwargs)

    def generation_blocker(self, *args, **kwargs):
        return self._controller.generation_blocker(*args, **kwargs)

    def can_ask(self, *args, **kwargs):
        return self._controller.can_ask(*args, **kwargs)

    def is_sensitive_data_redaction_enabled(self, *args, **kwargs):
        return self._controller.is_sensitive_data_redaction_enabled(*args, **kwargs)

    def redact_for_display(self, *args, **kwargs):
        return self._controller.redact_for_display(*args, **kwargs)

    def build_source_links(self, *args, **kwargs):
        return self._controller.build_source_links(*args, **kwargs)

    def authorize_source_open(self, uri: str):
        method = getattr(self._controller, "authorize_source_open", None)
        if method is None:
            raise PermissionError("L'apertura delle fonti non è disponibile")
        return method(uri)

    def verify_generated_quotations(self, text, chunks):
        checker = getattr(self._controller,'verify_generated_quotations', None)
        return checker(text, chunks) if checker else text

    def get_verified_evidence(self, chunks, *, query='', max_quotes=5,
                              cited_refs=None, cited_only=False):
        getter = getattr(self._controller, 'get_verified_evidence', None)
        return getter(chunks, query=query, max_quotes=max_quotes,
                      cited_refs=cited_refs, cited_only=cited_only) if getter else []

    def get_last_index_profile(self):
        return getattr(self._controller, "get_last_index_profile", lambda: {})()

    def get_selected_document_sources(self):
        return getattr(self._controller, "get_selected_document_sources", lambda: ("all", []))()

    def add_document_source(self, path):
        return self._controller.add_document_source(path)

    def remove_document_source(self, relative_path):
        return self._controller.remove_document_source(relative_path)

    def use_all_document_sources(self):
        return self._controller.use_all_document_sources()

    def get_last_index_errors(self, *args, **kwargs):
        return self._controller.get_last_index_errors(*args, **kwargs)

    def get_last_execution_device(self, *args, **kwargs):
        return self._controller.get_last_execution_device(*args, **kwargs)

    def get_execution_device(self, *args, **kwargs):
        return self._controller.get_execution_device(*args, **kwargs)

    def get_prism_status(self, *args, **kwargs):
        method = getattr(self._controller, "get_prism_status", None)
        return method(*args, **kwargs) if method else {"found": False, "pinned": False}

    def selected_runtime_name(self, *args, **kwargs):
        method = getattr(self._controller, "selected_runtime_name", None)
        return method(*args, **kwargs) if method else "llama.cpp"

    def get_diagnostics(self, *args, **kwargs):
        return self._controller.get_diagnostics(*args, **kwargs)

    def get_semantic_status(self):
        method = getattr(self._controller, "get_semantic_status", None)
        return method() if method else {"configured": False, "engine": "nessuno", "model_name": ""}

    def configure_local_semantic_model(self, *args, **kwargs):
        method = getattr(self._controller, "configure_local_semantic_model", None)
        if method is None:
            raise RuntimeError("Configurazione embedding non disponibile")
        return method(*args, **kwargs)

    def get_search_clarification(self, question, hits):
        getter = getattr(self._controller, "get_search_clarification", None)
        return getter(question, hits) if getter else None

    def search_sources(self, *args, **kwargs):
        return self._controller.search_sources(*args, **kwargs)

    def update_db(self, *args, **kwargs):
        return self._controller.update_db(*args, **kwargs)

    def clear_local_index(self, *args, **kwargs):
        return self._controller.clear_local_index(*args, **kwargs)

    def set_documents_folder(self, *args, **kwargs):
        return self._controller.set_documents_folder(*args, **kwargs)

    def set_model(self, *args, **kwargs):
        return self._controller.set_model(*args, **kwargs)

    def get_ranking_policy(self):
        getter = getattr(self._controller, "get_ranking_policy", None)
        return getter() if getter is not None else "neural_only"

    def set_ranking_policy(self, policy):
        setter = getattr(self._controller, "set_ranking_policy", None)
        if setter is None:
            raise RuntimeError("Politica ranking non configurabile")
        return setter(policy)

    def get_vague_hybrid_enabled(self):
        getter = getattr(self._controller, "get_vague_hybrid_enabled", None)
        return bool(getter()) if getter is not None else False

    def set_vague_hybrid_enabled(self, enabled):
        setter = getattr(self._controller, "set_vague_hybrid_enabled", None)
        if setter is None:
            raise RuntimeError("Recupero ibrido non configurabile")
        return setter(enabled)

    def get_rerank_diagnostics(self):
        getter = getattr(self._controller, "get_rerank_diagnostics", None)
        return getter() if getter is not None else {}

    def set_execution_device(self, *args, **kwargs):
        return self._controller.set_execution_device(*args, **kwargs)

    def set_sensitive_data_redaction(self, *args, **kwargs):
        return self._controller.set_sensitive_data_redaction(*args, **kwargs)

    def configure_prism_executable(self, *args, **kwargs):
        return self._controller.configure_prism_executable(*args, **kwargs)

    def import_existing_local_archive(self):
        """Explicit, optional import; no backend types leaked to the GUI."""
        return self._controller.import_existing_local_archive()

    def add_model_directory(self, *args, **kwargs):
        return self._controller.add_model_directory(*args, **kwargs)

    def add_model_file(self, *args, **kwargs):
        return self._controller.add_model_file(*args, **kwargs)


    def get_source_cards(self, chunks):
        getter = getattr(self._controller, "get_source_cards", None)
        return [SourceCard(**item) for item in getter(chunks)] if getter else None
