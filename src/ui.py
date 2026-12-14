import sys
import faulthandler
import os
import html
import re
from threading import Event
from time import monotonic
from pathlib import Path

from src.core_api import CoreAPI
from src.streaming_process import GenerationCancelled
from src.ui_format import render_conversation, format_terminal_report

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QDesktopServices
from src.ui_theme import THEME
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QPlainTextEdit,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


class AskWorker(QObject):
    """Qt adapter. All business logic executes behind the versioned core API."""
    finished = Signal(str, list, object)
    delta = Signal(str)
    reset = Signal()
    cancelled = Signal()
    error = Signal(str)

    def __init__(self, api, question):
        super().__init__()
        self.api = api
        self.question = question
        self.cancel_event = Event()

    def cancel(self):
        # Thread-safe by design; called from GUI thread, no queued Qt slot needed.
        self.cancel_event.set()

    def run(self):
        try:
            result = self.api.ask_stream(self.question, self.delta.emit,
                                         self.cancel_event, self.reset.emit)
            if self.cancel_event.is_set():
                raise GenerationCancelled()
        except GenerationCancelled:
            self.cancelled.emit()
        except Exception as exc:
            # Never send native process stderr with unredacted prompts to GUI.
            self.error.emit(str(exc))
        else:
            self.finished.emit(result.text, result.sources, result.metrics)


class SearchWorker(QObject):
    finished = Signal(list)
    error = Signal(str)
    cancelled = Signal()

    def __init__(self, controller, question, *, semantic_only=False, limit=5,
                 breadth="auto", rerank_with_ai=False):
        super().__init__()
        self.controller = controller
        self.question = question
        self.semantic_only = semantic_only
        self.limit = limit
        self.breadth = breadth
        self.rerank_with_ai = rerank_with_ai
        self.cancel_event = Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            if self.semantic_only:
                chunks = self.controller.search_sources(
                    self.question, semantic_only=True, limit=self.limit,
                    breadth=self.breadth, rerank_with_ai=self.rerank_with_ai,
                    cancel_event=self.cancel_event)
            else:
                chunks = self.controller.search_sources(self.question, cancel_event=self.cancel_event)
        except GenerationCancelled:
            self.cancelled.emit()
            return
        except Exception as exc:
            self.error.emit(str(exc))
            return
        if self.cancel_event.is_set():
            self.cancelled.emit()
        else:
            self.finished.emit(chunks)


class UpdateWorker(QObject):
    finished = Signal(list)
    error = Signal(str)
    cancelled = Signal()
    progress = Signal(int, int, str)

    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.cancel_event = Event()

    def cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            changes = self.controller.update_db(progress=self.progress.emit, cancel_event=self.cancel_event)
        except GenerationCancelled:
            self.cancelled.emit()
            return
        except Exception as exc:
            self.error.emit(str(exc))
            return
        if self.cancel_event.is_set():
            self.cancelled.emit()
        else:
            self.finished.emit(changes)


class RAGWindow(QWidget):
    def __init__(self, controller):
        super().__init__()
        # Dependency inversion: this view sees only CoreAPI, never RAGEngine/DB.
        self.controller = controller if isinstance(controller, CoreAPI) else CoreAPI(controller)
        controller = self.controller
        self._managed_bonsai = controller.get_backend_name() in ("OwnedBonsaiBackend", "LazyBonsaiBackend")
        self._managed_device_select = controller.get_backend_name() == "LazyBonsaiBackend"
        self.ask_thread = self.ask_worker = None
        self.search_thread = self.search_worker = None
        self.update_thread = self.update_worker = None
        self.thinking_dots = 0
        self._ask_started = None
        self._partial_text = ""
        self._last_paint = 0.0
        self._exit_when_idle = False
        self._chat_placeholder_visible = True
        self._chat_entries = []
        self._last_source_chunks = []
        self._last_source_query = ""
        self._source_open_uris = set()
        self._privacy_bound_labels = []
        self._current_view = "chat"
        self.setWindowTitle("SimpleLocalRag — Local AI Workspace")
        self.setGeometry(140, 85, 1330, 850)
        self.setMinimumSize(960, 590)
        self.setStyleSheet(THEME)
        self.setObjectName("root")

        # Permanent navigation rail: the main area remains scrollable on smaller screens.
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)
        sidebar_box = QVBoxLayout(sidebar)
        sidebar_box.setContentsMargins(16, 26, 16, 22)
        sidebar_box.setSpacing(12)
        brand = QLabel("◆  SimpleLocalRag")
        brand.setObjectName("brand")
        brand_subtitle = QLabel("LOCAL INTELLIGENCE LAB")
        brand_subtitle.setObjectName("brandSubtitle")
        sidebar_box.addWidget(brand)
        sidebar_box.addWidget(brand_subtitle)
        sidebar_box.addSpacing(30)
        nav_label = QLabel("WORKSPACE")
        nav_label.setObjectName("sidebarSection")
        sidebar_box.addWidget(nav_label)
        self.nav_documents = QPushButton("▣   Fonti · indicizzazione")
        self.nav_models = QPushButton("◇   Motore AI")
        self.nav_chat = QPushButton("▤   Conversazione")
        self.nav_sources = QPushButton("◫   Riferimenti")
        self.nav_history = QPushButton("▤   Cronologia")
        for button in (self.nav_chat, self.nav_models, self.nav_documents, self.nav_sources, self.nav_history):
            button.setObjectName("nav")
            button.setCheckable(True)
            sidebar_box.addWidget(button)
        self.nav_chat.setChecked(True)
        # Permanent Stop control: indexing may run while any page is open.
        self.index_global_status = QLabel("")
        self.index_global_status.setObjectName("sectionHint")
        self.index_global_status.setWordWrap(True)
        self.index_global_status.setVisible(False)
        sidebar_box.addWidget(self.index_global_status)
        self.index_global_stop = QPushButton("Interrompi indicizzazione")
        self.index_global_stop.setObjectName("stopGeneration")
        self.index_global_stop.setToolTip("Richiedi l'arresto sicuro dell'indicizzazione")
        self.index_global_stop.clicked.connect(self.cancel_indexing)
        self.index_global_stop.setEnabled(False)
        self.index_global_stop.setVisible(False)
        sidebar_box.addWidget(self.index_global_stop)
        sidebar_box.addStretch(1)
        local_tag = QLabel("●  PRIVATE BY DESIGN")
        local_tag.setObjectName("sidebarSection")
        sidebar_box.addWidget(local_tag)
        self.redaction_btn = QPushButton()
        self.redaction_btn.setObjectName("privacyToggle")
        self.redaction_btn.setCheckable(True)
        self.redaction_btn.setChecked(controller.is_sensitive_data_redaction_enabled())
        self.redaction_btn.toggled.connect(self.on_redaction_toggled)
        sidebar_box.addWidget(self.redaction_btn)
        self.diagnostics_btn = QPushButton("Test sistema")
        self.diagnostics_btn.clicked.connect(self.show_diagnostics)
        sidebar_box.addWidget(self.diagnostics_btn)
        footer = QLabel(f"LOCAL · NO CLOUD · v{controller.get_app_version()}")
        footer.setObjectName("footer")
        footer.setWordWrap(True)
        sidebar_box.addWidget(footer)

        # Main content: cards are independent, with no horizontal scroll in normal desktop sizes.
        content = QWidget()
        content.setObjectName("mainContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 23, 28, 28)
        layout.setSpacing(17)
        hero = QWidget()
        hero.setObjectName("heroCard")
        hero_box = QVBoxLayout(hero)
        hero_box.setContentsMargins(24, 22, 24, 22)
        hero_box.setSpacing(6)
        eyebrow = QLabel("◈   OFFLINE AI / PERSONAL KNOWLEDGE")
        eyebrow.setObjectName("heroEyebrow")
        title = QLabel("La tua conoscenza, senza cloud.")
        self.hero_title = title
        title.setObjectName("heroTitle")
        subtitle = QLabel("Ricerca locale, modelli GGUF e risposte documentate. Privacy sotto il tuo controllo.")
        self.hero_subtitle = subtitle
        subtitle.setObjectName("heroSubtitle")
        subtitle.setWordWrap(True)
        hero_box.addWidget(eyebrow)
        hero_box.addWidget(title)
        hero_box.addWidget(subtitle)
        self.status_label = QLabel(
            f"Backend: {controller.get_backend_name()}   ·   Retrieval: {controller.get_retrieval_mode()}   ·   "
            f"DB: {'SQLCipher' if controller.get_database_security_mode() == 'sqlcipher' else 'SQLite non cifrato'}"
        )
        self.status_label.setObjectName("statusBadge")
        self.status_label.setWordWrap(True)
        hero_box.addWidget(self.status_label)
        self.hero_model_label = QLabel("")
        self.hero_model_label.setObjectName("sectionHint")
        hero_box.addWidget(self.hero_model_label)
        for kind, entries in (("Configurazione", controller.get_settings_warnings()),
                              ("Setup", controller.get_setup_issues())):
            for message in entries:
                warning_label = QLabel()
                warning_label.setObjectName("privacyWarn")
                warning_label.setWordWrap(True)
                self._privacy_bound_labels.append((warning_label, kind + ": ", message))
                hero_box.addWidget(warning_label)
        self.hero_card = hero
        layout.addWidget(hero)

        # Home is the daily workspace. Quick actions use the SAME CoreAPI calls
        # as the advanced Documenti and Motore AI pages: no second controller,
        # duplicated index state, or independently persisted model choice.
        self.home_quick_panel = QWidget()
        self.home_quick_panel.setObjectName("homeQuickPanel")
        home_box = QVBoxLayout(self.home_quick_panel)
        home_box.setContentsMargins(16, 13, 16, 13)
        home_box.setSpacing(8)
        quick_header = QHBoxLayout()
        quick_title = QLabel("Avvio rapido")
        quick_title.setObjectName("sectionTitle")
        quick_header.addWidget(quick_title)
        quick_hint = QLabel("Cartella e modello qui; impostazioni avanzate nei menu laterali")
        quick_hint.setObjectName("sectionHint")
        quick_hint.setWordWrap(True)
        quick_header.addWidget(quick_hint, 1)
        home_box.addLayout(quick_header)

        home_docs_row = QHBoxLayout()
        self.home_documents_label = QLabel("Documenti")
        self.home_documents_label.setObjectName("quickLabel")
        self.home_folder_status = QLabel("")
        self._home_index_state = "Sincronizza i documenti con Indicizza"
        self.home_folder_status.setObjectName("homeSummary")
        self.home_folder_status.setWordWrap(True)
        self.home_choose_folder_btn = QPushButton("Scegli cartella")
        self.home_choose_folder_btn.setToolTip("Seleziona la cartella locale dei documenti")
        self.home_choose_folder_btn.clicked.connect(self.choose_folder)
        self.home_index_btn = QPushButton("Indicizza")
        self.home_index_btn.setObjectName("secondary")
        self.home_index_btn.setToolTip("Aggiorna l'indice dei documenti selezionati")
        self.home_index_btn.clicked.connect(self.update_db)
        self.home_documents_settings_btn = QPushButton("Gestisci")
        self.home_documents_settings_btn.clicked.connect(lambda: self._navigate_to("documents"))
        home_docs_row.addWidget(self.home_documents_label)
        home_docs_row.addWidget(self.home_folder_status, 1)
        home_docs_row.addWidget(self.home_choose_folder_btn)
        home_docs_row.addWidget(self.home_index_btn)
        home_docs_row.addWidget(self.home_documents_settings_btn)
        home_box.addLayout(home_docs_row)
        # Daily chat contains only the selected library and model. Advanced
        # source management remains available under the dedicated Fonti tab.
        quick_title.setVisible(False)
        quick_hint.setVisible(False)
        self.home_documents_label.setText("Cartella attiva")
        self.home_choose_folder_btn.setVisible(False)
        self.home_index_btn.setVisible(False)
        self.home_documents_settings_btn.setVisible(False)

        home_models_row = QHBoxLayout()
        home_models_title = QLabel("Modello AI")
        home_models_title.setObjectName("quickLabel")
        self.home_model_select = QComboBox()
        self.home_model_select.setAccessibleName("Modello attivo nella conversazione")
        self.home_model_select.setToolTip("Seleziona un modello locale gia' rilevato")
        self.home_model_select.currentIndexChanged.connect(self.on_home_model_selected)
        self.home_open_gguf_btn = QPushButton("Apri GGUF")
        self.home_open_gguf_btn.clicked.connect(self.choose_model_file)
        self.home_models_settings_btn = QPushButton("Impostazioni")
        self.home_models_settings_btn.clicked.connect(lambda: self._navigate_to("models"))
        home_models_row.addWidget(home_models_title)
        home_models_row.addWidget(self.home_model_select, 1)
        home_models_row.addWidget(self.home_open_gguf_btn)
        home_models_row.addWidget(self.home_models_settings_btn)
        home_box.addLayout(home_models_row)
        self.home_open_gguf_btn.setVisible(False)
        self.home_models_settings_btn.setVisible(False)
        self.home_runtime_status = QLabel("")
        self.home_runtime_status.setObjectName("sectionHint")
        self.home_runtime_status.setWordWrap(True)
        home_box.addWidget(self.home_runtime_status)
        self.home_runtime_status.setVisible(False)
        layout.addWidget(self.home_quick_panel)

        # Document management card.
        self.workspace_panel = QWidget()
        self.workspace_panel.setObjectName("panel")
        doc_box = QVBoxLayout(self.workspace_panel)
        doc_box.setContentsMargins(20, 17, 20, 18)
        doc_box.setSpacing(10)
        section = QLabel("Biblioteca documenti")
        section.setObjectName("sectionTitle")
        doc_box.addWidget(section)
        subtitle_doc = QLabel("Indicizza PDF, TXT e DOCX in locale. Nessun upload.")
        subtitle_doc.setObjectName("sectionHint")
        doc_box.addWidget(subtitle_doc)
        self.folder_label = QLabel("Sorgente")
        self.folder_path = QLineEdit()
        self.folder_path.setReadOnly(True)
        self.folder_browse = QPushButton("Apri cartella")
        self.folder_browse.clicked.connect(self.choose_folder)
        folder_row = QHBoxLayout()
        folder_row.setSpacing(8)
        folder_row.addWidget(self.folder_label)
        folder_row.addWidget(self.folder_path, 1)
        folder_row.addWidget(self.folder_browse)
        doc_box.addLayout(folder_row)
        sources_hint = QLabel("Puoi combinare sottocartelle e singoli file della biblioteca. "
                              "Per fonti esterne, cambia prima la cartella principale a un loro antenato comune. "
                              "Nessun documento viene copiato.")
        sources_hint.setObjectName("sectionHint")
        sources_hint.setWordWrap(True)
        doc_box.addWidget(sources_hint)
        source_actions = QHBoxLayout()
        self.doc_add_folder_btn = QPushButton("Aggiungi sottocartella")
        self.doc_add_folder_btn.clicked.connect(self.add_source_folder)
        self.doc_add_files_btn = QPushButton("Aggiungi file")
        self.doc_add_files_btn.clicked.connect(self.add_source_files)
        self.doc_use_all_btn = QPushButton("Tutta la cartella")
        self.doc_use_all_btn.clicked.connect(self.use_all_sources)
        source_actions.addWidget(self.doc_add_folder_btn)
        source_actions.addWidget(self.doc_add_files_btn)
        source_actions.addWidget(self.doc_use_all_btn)
        doc_box.addLayout(source_actions)
        chosen_row = QHBoxLayout()
        self.doc_selected_sources = QComboBox()
        self.doc_selected_sources.setAccessibleName("Sorgenti selezionate")
        self.doc_remove_source_btn = QPushButton("Rimuovi selezione")
        self.doc_remove_source_btn.clicked.connect(self.remove_selected_source)
        chosen_row.addWidget(self.doc_selected_sources, 1)
        chosen_row.addWidget(self.doc_remove_source_btn)
        doc_box.addLayout(chosen_row)
        self.index_profile_label = QLabel("Ultima indicizzazione: nessuna misurazione")
        self.index_profile_label.setObjectName("sectionHint")
        self.index_profile_label.setWordWrap(True)
        doc_box.addWidget(self.index_profile_label)
        self.update_btn = QPushButton("Aggiorna database documenti")
        self.update_btn.setObjectName("secondary")
        self.update_btn.clicked.connect(self.update_db)
        self.clear_index_btn = QPushButton("Pulisci indice locale")
        self.clear_index_btn.setObjectName("danger")
        self.clear_index_btn.clicked.connect(self.clear_local_index)
        actions = QHBoxLayout()
        actions.addWidget(self.update_btn)
        self.cancel_index_btn = QPushButton("Interrompi indicizzazione")
        self.cancel_index_btn.setEnabled(False)
        self.cancel_index_btn.clicked.connect(self.cancel_indexing)
        actions.addWidget(self.cancel_index_btn)
        actions.addWidget(self.clear_index_btn)
        doc_box.addLayout(actions)
        self.update_progress = QProgressBar()
        self.update_progress.setVisible(False)
        self.update_progress.setRange(0, 0)
        doc_box.addWidget(self.update_progress)
        self.index_progress_phase = QLabel("")
        self.index_progress_phase.setObjectName("sectionHint")
        doc_box.addWidget(self.index_progress_phase)
        layout.addWidget(self.workspace_panel)

        # Model selector and hardware strategy card.
        self.model_panel = QWidget()
        self.model_panel.setObjectName("panel")
        model_box = QVBoxLayout(self.model_panel)
        model_box.setContentsMargins(20, 17, 20, 18)
        model_box.setSpacing(10)
        section = QLabel("Motore AI & hardware")
        section.setObjectName("sectionTitle")
        model_box.addWidget(section)
        self.model_label = QLabel("Modello generativo GGUF")
        self.model_search = QLineEdit()
        self.model_search.setPlaceholderText("Cerca Qwen, Bonsai, Mistral…")
        self.model_search.textChanged.connect(self.filter_models)
        self.model_select = QComboBox()
        self.all_model_entries = self._load_model_entries()
        self.all_models = [entry["id"] for entry in self.all_model_entries]
        self.selected_model_id = controller.get_selected_model()
        self.model_select.currentIndexChanged.connect(self.on_model_selected)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_label)
        model_row.addWidget(self.model_search, 1)
        model_row.addWidget(self.model_select, 2)
        model_box.addLayout(model_row)
        self.refresh_models_btn = QPushButton("Scansiona modelli locali")
        self.refresh_models_btn.setToolTip(
            "Cerca i GGUF del progetto e delle cartelle autorizzate, e legge gli archivi "
            "GGUF locali preesistenti senza avviare servizi esterni o copiare file."
        )
        self.refresh_models_btn.clicked.connect(self.scan_local_models)
        self.add_models_folder_btn = QPushButton("Aggiungi cartella GGUF")
        self.add_models_folder_btn.clicked.connect(self.choose_models_folder)
        self.add_model_file_btn = QPushButton("Apri file GGUF")
        self.add_model_file_btn.clicked.connect(self.choose_model_file)
        self.connect_prism_btn = QPushButton("Collega Prism")
        self.connect_prism_btn.clicked.connect(self.choose_prism_executable)
        self.model_count_label = QLabel("")
        self.model_count_label.setObjectName("sectionHint")
        model_actions = QHBoxLayout()
        model_actions.addWidget(self.refresh_models_btn)
        model_actions.addWidget(self.add_models_folder_btn)
        model_actions.addWidget(self.add_model_file_btn)
        model_actions.addWidget(self.connect_prism_btn)
        model_actions.addWidget(self.model_count_label)
        model_box.addLayout(model_actions)
        # Legacy local archive compatibility is OPT-IN. The application never
        # needs Ollama or its daemon; the user can instead choose any raw GGUF.
        archive_row = QHBoxLayout()
        self.import_archive_btn = QPushButton("Importa archivio locale (facoltativo)")
        self.import_archive_btn.setToolTip(
            "Legge modelli GGUF gia' salvati in un archivio locale compatibile. "
            "Non installa o avvia Ollama, non usa la rete e non copia i modelli."
        )
        self.import_archive_btn.clicked.connect(self.import_local_archive)
        archive_row.addWidget(self.import_archive_btn)
        archive_hint = QLabel("Solo archivi preesistenti: su PC pulito usa 'Apri file GGUF'.")
        archive_hint.setObjectName("sectionHint")
        archive_hint.setWordWrap(True)
        archive_row.addWidget(archive_hint, 1)
        model_box.addLayout(archive_row)
        sem_config = QHBoxLayout()
        self.semantic_model_btn = QPushButton("Configura embeddings locali")
        self.semantic_model_btn.setToolTip(
            "Seleziona un modello preinstallato in models/embedding; "
            "non scarica modelli né modifica quelli generativi")
        self.semantic_model_btn.clicked.connect(self.choose_semantic_model)
        self.semantic_model_profile = QComboBox()
        self.semantic_model_profile.addItem("Multilingual E5", "e5")
        self.semantic_model_profile.addItem("Qwen3 Embedding", "qwen3")
        self.semantic_model_profile.addItem("Generico", "generic")
        status = controller.get_semantic_status()
        self.semantic_model_status = QLabel(
            "Embedding: " + (status["model_name"] if status["configured"] else "non configurato"))
        self.semantic_model_status.setWordWrap(True)
        self.semantic_model_status.setObjectName("sectionHint")
        sem_config.addWidget(self.semantic_model_btn)
        sem_config.addWidget(self.semantic_model_profile)
        sem_config.addWidget(self.semantic_model_status, 1)
        model_box.addLayout(sem_config)
        device_row = QHBoxLayout()
        device_label = QLabel("Esecuzione")
        device_label.setObjectName("sectionHint")
        self.device_select = QComboBox()
        self.device_select.addItem("Automatica", userData="auto")
        self.device_select.addItem("GPU", userData="gpu")
        self.device_select.addItem("CPU / RAM", userData="cpu")
        device_mode = getattr(controller, "get_execution_device", lambda: "auto")()
        device_index = {"auto": 0, "gpu": 1, "cpu": 2}.get(device_mode, 0)
        self.device_select.setCurrentIndex(device_index)
        self.device_select.currentIndexChanged.connect(self.on_device_selected)
        self.device_status_label = QLabel("")
        self.device_status_label.setObjectName("sectionHint")
        self.device_status_label.setWordWrap(True)
        device_row.addWidget(device_label)
        device_row.addWidget(self.device_select)
        device_row.addWidget(self.device_status_label, 1)
        model_box.addLayout(device_row)
        ranking_title = QLabel("Ricerca documenti · impostazioni avanzate")
        ranking_title.setObjectName("sectionTitle")
        model_box.addWidget(ranking_title)
        ranking_row = QHBoxLayout()
        ranking_row.addWidget(QLabel("Ranking"))
        self.ranking_policy_select = QComboBox()
        self.ranking_policy_select.addItem("Neurale (baseline consigliata)", "neural_only")
        self.ranking_policy_select.addItem("BGE-M3 primo (alternativa)", "m3_first")
        self.ranking_policy_select.addItem("RRF ensemble (sperimentale)", "ensemble_rrf")
        selected_ranking = controller.get_ranking_policy()
        selected_idx = {"neural_only": 0, "m3_first": 1, "ensemble_rrf": 2}.get(selected_ranking, 0)
        self.ranking_policy_select.setCurrentIndex(max(0, selected_idx))
        self.ranking_policy_select.currentIndexChanged.connect(self.on_ranking_policy_selected)
        ranking_row.addWidget(self.ranking_policy_select, 1)
        model_box.addLayout(ranking_row)
        hybrid_row = QHBoxLayout()
        hybrid_row.addWidget(QLabel("Descrizioni vaghe"))
        self.vague_hybrid_select = QComboBox()
        self.vague_hybrid_select.addItem("Baseline (verificata)", False)
        self.vague_hybrid_select.addItem("Protezione BM25 (sperimentale)", True)
        self.vague_hybrid_select.setCurrentIndex(1 if controller.get_vague_hybrid_enabled() else 0)
        self.vague_hybrid_select.currentIndexChanged.connect(self.on_vague_hybrid_selected)
        hybrid_row.addWidget(self.vague_hybrid_select, 1)
        self.rank_diagnostics_btn = QPushButton("Diagnostica ultimo reranking")
        self.rank_diagnostics_btn.clicked.connect(self.show_rank_diagnostics)
        hybrid_row.addWidget(self.rank_diagnostics_btn)
        model_box.addLayout(hybrid_row)
        advanced_hint = QLabel("Le modalita sperimentali non hanno ancora una superiorita verificata sui documenti reali. Nessun dato viene inviato online.")
        advanced_hint.setObjectName("sectionHint")
        advanced_hint.setWordWrap(True)
        model_box.addWidget(advanced_hint)
        self.active_runtime_label = QLabel("")
        self.active_runtime_label.setObjectName("runtimeBadge")
        self.active_runtime_label.setWordWrap(True)
        model_box.addWidget(self.active_runtime_label)
        layout.addWidget(self.model_panel)

        # Chat and citations occupy distinct panes, inspired by KOMA reader panels.
        self.conversation_section = QWidget()
        self.conversation_section.setObjectName("conversationSection")
        body_row = QHBoxLayout(self.conversation_section)
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(14)
        self.chat_panel = QWidget()
        self.chat_panel.setObjectName("chatPanel")
        chat_box = QVBoxLayout(self.chat_panel)
        chat_box.setContentsMargins(17, 16, 17, 17)
        chat_box.setSpacing(10)
        chat_title = QLabel("Conversazione")
        chat_title.setObjectName("sectionTitle")
        chat_box.addWidget(chat_title)
        self.chat_history = QTextBrowser()
        self.chat_history.setObjectName("conversation")
        self.chat_history.setReadOnly(True)
        self.chat_history.setOpenLinks(False)
        self.chat_history.setOpenExternalLinks(False)
        self.chat_history.setMinimumHeight(240)
        self.chat_history.setHtml(render_conversation([]))
        chat_box.addWidget(self.chat_history, 1)
        self.question_box = QTextEdit()
        self.question_box.setPlaceholderText("Chiedi qualcosa sui tuoi documenti…")
        self.question_box.setFixedHeight(78)
        chat_box.addWidget(self.question_box)
        self.ask_btn = QPushButton("Rispondi con AI")
        self.ask_btn.setObjectName("primary")
        self.ask_btn.clicked.connect(self.ask_question)
        self.ask_btn.setEnabled(controller.can_ask())
        self.ask_btn.setToolTip(controller.generation_blocker() or "Genera una risposta con un modello locale")
        self.search_sources_btn = QPushButton("Cerca nei documenti")
        self.search_sources_btn.setObjectName("secondary")
        self.search_sources_btn.clicked.connect(self.search_sources)
        self.search_sources_btn.setToolTip("Ricerca adattiva locale: BM25, significato, memoria dei documenti e fonti verificabili")
        self.ask_btn.setToolTip((controller.generation_blocker() or "Genera una risposta con un modello locale") + " · Cerca nei documenti e sintetizza una risposta")
        chat_actions = QHBoxLayout()
        chat_actions.addWidget(self.ask_btn, 2)
        chat_actions.addWidget(self.search_sources_btn, 1)
        self.stop_btn = QPushButton("Interrompi")
        self.stop_btn.setObjectName("stopGeneration")
        self.stop_btn.setToolTip("Termina il processo locale e conserva il testo già ricevuto")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.cancel_generation)
        chat_box.addLayout(chat_actions)
        action_hint = QLabel("CERCA: recupero adattivo di fonti, anche per significato.  ·  RISPONDI: sintetizza le fonti con il modello locale.")
        action_hint.setObjectName("actionHint")
        action_hint.setWordWrap(True)
        chat_box.addWidget(action_hint)
        action_hint.setVisible(False)
        # Compatibility alias, not a second visible search mode.
        self.semantic_search_btn = self.search_sources_btn
        self.semantic_result_count = QComboBox()
        for n in (3, 5, 10, 20, 30):
            self.semantic_result_count.addItem(f"{n} risultati", n)
        self.semantic_result_count.setCurrentIndex(2 if os.environ.get("SLR_DEV_DEMO") == "1" else 1)
        self.semantic_result_count.setToolTip("Numero massimo di estratti per la ricerca manuale delle fonti; non modifica le otto evidenze del RAG pubblico.")
        if self._managed_bonsai:
            model_box.addWidget(QLabel("Ricerca manuale fonti · numero risultati"))
        model_box.addWidget(self.semantic_result_count)
        self.semantic_ai_rerank = QPushButton("Rivaluta con Bonsai / modello locale (più lento)")
        self.semantic_ai_rerank.setObjectName("semanticRerank")
        self.semantic_ai_rerank.setCheckable(True)
        self.semantic_ai_rerank.setToolTip(
            "Opzionale: una generazione locale riordina fino a 12 passaggi. "
            "Se fallisce, resta l'ordine embedding. Nessun file viene alterato.")
        self.semantic_ai_rerank.setChecked(False)
        model_box.addWidget(self.semantic_ai_rerank)
        semantic_hint = QLabel(
            "Ricerca automatica: interpreta la domanda, combina indice lessicale e semantico e confronta gli estratti. "
            "I risultati sono possibili corrispondenze, non prove di verità. "
            + ("CrossEncoder locale BGE attivo." if status.get("neural_reranker_active")
               else "Reranker neurale non installato: ranking E5/RRF."))
        semantic_hint.setWordWrap(True)
        semantic_hint.setObjectName("actionHint")
        model_box.addWidget(semantic_hint)
        chat_box.addWidget(self.stop_btn)
        self.generation_hint = QLabel("")
        self.generation_hint.setObjectName("sectionHint")
        self.generation_hint.setWordWrap(True)
        chat_box.addWidget(self.generation_hint)
        self.thinking_label = QLabel("")
        self.thinking_label.setObjectName("sectionHint")
        chat_box.addWidget(self.thinking_label)
        self.performance_label = QLabel("Streaming locale · pronto")
        self.performance_label.setObjectName("performanceBadge")
        chat_box.addWidget(self.performance_label)
        body_row.addWidget(self.chat_panel, 3)

        self.source_panel = QWidget()
        self.source_panel.setObjectName("sourcePanel")
        source_box = QVBoxLayout(self.source_panel)
        source_box.setContentsMargins(17, 16, 17, 17)
        source_box.setSpacing(10)
        self.sources_label = QLabel("Fonti e riferimenti")
        self.sources_label.setObjectName("sectionTitle")
        source_box.addWidget(self.sources_label)
        source_hint = QLabel("Candidati del recupero, NON prove automatiche della risposta. "
                             "Le fonti effettivamente citate sono contrassegnate. "
                             "Per aprire gli originali disattiva la censura.")
        source_hint.setWordWrap(True)
        source_hint.setObjectName("sectionHint")
        source_box.addWidget(source_hint)
        self.sources_box = QTextBrowser()
        self.sources_box.setObjectName("sources")
        self.sources_box.setReadOnly(True)
        self.sources_box.setOpenLinks(False)
        self.sources_box.setOpenExternalLinks(False)
        self.sources_box.anchorClicked.connect(self.open_source_link)
        self.sources_box.setMinimumHeight(300)
        source_box.addWidget(self.sources_box, 1)
        body_row.addWidget(self.source_panel, 2)
        # Privacy-first transcript view: history belongs to the current
        # session only, never silently written as a plaintext file.
        self.history_panel = QWidget()
        self.history_panel.setObjectName("panel")
        history_layout = QVBoxLayout(self.history_panel)
        history_layout.addWidget(QLabel("Cronologia della sessione"))
        self.history_note = QLabel("Le conversazioni non vengono salvate su disco automaticamente.")
        self.history_note.setObjectName("sectionHint")
        history_layout.addWidget(self.history_note)
        self.history_browser = QTextBrowser()
        self.history_browser.setReadOnly(True)
        self.history_browser.setOpenLinks(False)
        self.history_browser.setOpenExternalLinks(False)
        history_layout.addWidget(self.history_browser)
        self.history_browser.setHtml(render_conversation([]))
        # The conversation is the primary workflow: keep it above setup cards.
        layout.removeWidget(self.workspace_panel)
        layout.removeWidget(self.model_panel)
        layout.addWidget(self.conversation_section, 1)
        layout.addWidget(self.workspace_panel)
        layout.addWidget(self.model_panel)
        layout.addWidget(self.history_panel)
        footer_main = QLabel("SimpleLocalRag  ·  Local-first knowledge engine  ·  Documenti sempre sul tuo computer")
        footer_main.setObjectName("footer")
        layout.addWidget(footer_main)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("mainScroll")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(content)
        root = QHBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(sidebar)
        root.addWidget(self.scroll_area, 1)
        self.setLayout(root)
        # Real view switching, not just scrolling to a widget already visible.
        self.nav_documents.clicked.connect(lambda: self._navigate_to("documents"))
        self.nav_models.clicked.connect(lambda: self._navigate_to("models"))
        self.nav_chat.clicked.connect(lambda: self._navigate_to("chat"))
        self.nav_sources.clicked.connect(lambda: self._navigate_to("sources"))
        self.nav_history.clicked.connect(lambda: self._navigate_to("history"))
        for button, hint in ((self.nav_documents, "Gestisci e indicizza documenti"),
                             (self.nav_models, "Scegli GGUF, motore e hardware"),
                             (self.nav_chat, "Scrivi domande e leggi risposte con le fonti"),
                             (self.nav_sources, "Esamina gli estratti e apri i file autorizzati"),
                             (self.nav_history, "Leggi la cronologia della sessione corrente")):
            button.setToolTip(hint)
            button.setAccessibleName(hint)
        self.thinking_timer = QTimer(self)
        self.thinking_timer.timeout.connect(self.animate_thinking)
        self.filter_models("")
        self._update_ask_button_state()
        self.update_redaction_view()
        self.refresh_source_selection()
        self._navigate_to("chat")
        if self._managed_bonsai:
            # This release has a fixed, validated model/runtime/retrieval profile.
            # Keep source-search result count available; hide unsupported changes.
            for widget in (self.refresh_models_btn, self.add_models_folder_btn,
                           self.add_model_file_btn, self.connect_prism_btn,
                           self.import_archive_btn, archive_hint, self.model_search,
                           self.semantic_model_btn, self.semantic_model_profile,
                           ranking_title,
                           advanced_hint, self.rank_diagnostics_btn,
                           self.home_open_gguf_btn):
                widget.hide()
            for row in (ranking_row, hybrid_row):
                for i in range(row.count()):
                    widget = row.itemAt(i).widget()
                    if widget is not None:
                        widget.hide()
            self.model_label.setText("Modello incluso")
            self.semantic_model_status.setText("Embedding: multilingual-e5-small (CPU)")
            if not self._managed_device_select:
                self.device_select.hide()
                device_label.hide()
            self.home_runtime_status.show()
            self.update_runtime_display()

    def _navigate_to(self, view):
        """Switch between real workspace views without reparenting Qt widgets.

        Sources remain next to the chat in conversation view; the Fonti view
        expands the same sources widget to the entire content area. Keeping a
        single source browser also preserves the link authorization state.
        """
        if view not in ("documents", "models", "chat", "sources", "history"):
            raise ValueError("Sezione workspace sconosciuta")
        self._current_view = view
        for name, button in (("documents", self.nav_documents),
                             ("models", self.nav_models),
                             ("chat", self.nav_chat),
                             ("sources", self.nav_sources),
                             ("history", self.nav_history)):
            button.setChecked(name == view)
        self.hero_card.setVisible(view != "chat")
        self.home_quick_panel.setVisible(view == "chat")
        self.workspace_panel.setVisible(view == "documents")
        self.model_panel.setVisible(view == "models")
        self.history_panel.setVisible(view == "history")
        self.conversation_section.setVisible(view in ("chat", "sources"))
        self.chat_panel.setVisible(view == "chat")
        self.source_panel.setVisible(view in ("chat", "sources"))
        titles = {
            "documents": ("Biblioteca locale", "Indicizza e gestisci le fonti dei tuoi documenti."),
            "models": (("Motore AI locale", "Bonsai 2.5 per le risposte ed E5 su CPU per la ricerca.")
                       if self._managed_bonsai else ("Motori AI locali", "Seleziona un file GGUF, il runtime e la modalità CPU/GPU.")),
            "chat": ("La tua conoscenza, senza cloud.", "Cerca tra i documenti e ottieni risposte con riferimenti."),
            "sources": ("Fonti e riferimenti", "Esamina gli estratti; apri i documenti solo se autorizzato."),
            "history": ("Cronologia", "Conversazione della sessione corrente, senza salvataggi non richiesti."),
        }
        self.hero_title.setText(titles[view][0])
        self.hero_subtitle.setText(titles[view][1])
        # Reset the scroll position when entering another view. Without this,
        # clicking the sidebar often appeared to do nothing on tall screens.
        self.scroll_area.verticalScrollBar().setValue(0)

    def on_ranking_policy_selected(self, index):
        policy = self.ranking_policy_select.itemData(index) if index >= 0 else None
        if policy is None:
            return
        try:
            self.controller.set_ranking_policy(policy)
        except Exception as exc:
            QMessageBox.warning(self, "Ranking", self.controller.redact_for_display(str(exc)))
            current = self.controller.get_ranking_policy()
            self.ranking_policy_select.blockSignals(True)
            self.ranking_policy_select.setCurrentIndex({"neural_only": 0, "m3_first": 1, "ensemble_rrf": 2}.get(current, 0))
            self.ranking_policy_select.blockSignals(False)

    def on_vague_hybrid_selected(self, index):
        enabled = self.vague_hybrid_select.itemData(index) if index >= 0 else None
        if type(enabled) is not bool:
            return
        try:
            self.controller.set_vague_hybrid_enabled(enabled)
        except Exception as exc:
            QMessageBox.warning(self, "Ricerca vaga", self.controller.redact_for_display(str(exc)))
            current = self.controller.get_vague_hybrid_enabled()
            self.vague_hybrid_select.blockSignals(True)
            self.vague_hybrid_select.setCurrentIndex(1 if current else 0)
            self.vague_hybrid_select.blockSignals(False)

    def show_rank_diagnostics(self):
        d = self.controller.get_rerank_diagnostics()
        if not d.get("applied"):
            msg = "Nessun reranking neurale registrato nell ultima ricerca. Esegui una ricerca nelle fonti per generare la diagnostica."
        else:
            msg = (f"Politica applicata: {d['policy']}\n"
                   f"Passaggi valutati: {d['reranked']}\n"
                   f"Posizione dopo cross-encoder del primo candidato iniziale: {d['initial_top_after_neural']}\n"
                   f"Posizione finale del migliore neurale: {d['neural_top_after_policy']}\n"
                   f"Candidati retrocessi di almeno 5 posizioni dal cross-encoder: {d['large_demotions']}\n"
                   "Le posizioni non sono probabilita di correttezza e non dimostrano fedelta delle fonti.")
        QMessageBox.information(self, "Diagnostica ranking (anonima)", msg)

    def on_device_selected(self, index):
        mode = self.device_select.itemData(index) if index >= 0 else None
        if mode not in ("auto", "gpu", "cpu"):
            return
        try:
            self.controller.set_execution_device(mode)
        except Exception as exc:
            QMessageBox.warning(self, "Accelerazione", self.controller.redact_for_display(str(exc)))
            current = getattr(self.controller, "get_execution_device", lambda: "auto")()
            self.device_select.blockSignals(True)
            self.device_select.setCurrentIndex({"auto": 0, "gpu": 1, "cpu": 2}.get(current, 0))
            self.device_select.blockSignals(False)
        self.update_runtime_display()

    def _update_ask_button_state(self, enabled=True):
        if not enabled:
            # Runtime integrity checks may hash binaries on the UI thread.
            # A disabled button needs no preflight; actual inference still verifies.
            self.ask_btn.setEnabled(False)
            return
        self.update_runtime_display()
        blocker = self.controller.generation_blocker()
        self.ask_btn.setEnabled(enabled and blocker is None)
        self.ask_btn.setToolTip(blocker or "Genera una risposta con il modello GGUF locale")
        self.generation_hint.setText(
            "Generazione bloccata: " + self.controller.redact_for_display(blocker)
            if blocker else ("Bonsai si avvia alla prima domanda; i controlli locali restano obbligatori."
                             if self._managed_bonsai and "prima richiesta" in self.controller.selected_runtime_name()
                             else "Motore locale pronto" if self._managed_bonsai
                             else "Motore selezionabile · compatibilità da confermare con la prima inferenza"))

    def choose_semantic_model(self):
        from src.config import LLAMACPP_EMBEDDING_MODELS_DIR
        start = str(Path(LLAMACPP_EMBEDDING_MODELS_DIR).resolve())
        folder = QFileDialog.getExistingDirectory(
            self, "Scegli modello embedding già installato", start)
        if not folder:
            return
        try:
            status = self.controller.configure_local_semantic_model(
                folder, profile=str(self.semantic_model_profile.currentData()))
        except Exception as exc:
            QMessageBox.warning(self, "Embedding locale", self.controller.redact_for_display(str(exc)))
            return
        self.semantic_model_status.setText("Embedding: " + status["model_name"])
        self.append_system_message("Ricerca per significato configurata. Alla prima ricerca "
                                   "saranno calcolati gli embedding del database locale.")

    def set_interaction_enabled(self, enabled):
        if not enabled and os.environ.get("SLR_DEV_DEMO") == "1":
            faulthandler.dump_traceback_later(30, repeat=True)
        self._update_ask_button_state(enabled)
        self.search_sources_btn.setEnabled(enabled)
        self.semantic_search_btn.setEnabled(enabled)
        self.semantic_result_count.setEnabled(enabled)
        self.semantic_ai_rerank.setEnabled(enabled)
        self.semantic_model_btn.setEnabled(enabled)
        self.semantic_model_profile.setEnabled(enabled)
        self.redaction_btn.setEnabled(enabled)
        self.diagnostics_btn.setEnabled(enabled)
        self.update_btn.setEnabled(enabled)
        self.cancel_index_btn.setEnabled(False)
        self.clear_index_btn.setEnabled(enabled)
        self.folder_browse.setEnabled(enabled)
        self.doc_add_folder_btn.setEnabled(enabled)
        self.doc_add_files_btn.setEnabled(enabled)
        self.doc_use_all_btn.setEnabled(enabled)
        self.doc_remove_source_btn.setEnabled(enabled)
        self.doc_selected_sources.setEnabled(enabled)
        self.home_choose_folder_btn.setEnabled(enabled)
        self.home_index_btn.setEnabled(enabled)
        self.home_model_select.setEnabled(enabled)
        self.home_open_gguf_btn.setEnabled(enabled)
        self.home_documents_settings_btn.setEnabled(enabled)
        self.home_models_settings_btn.setEnabled(enabled)
        self.refresh_models_btn.setEnabled(enabled)
        self.import_archive_btn.setEnabled(enabled)
        self.add_models_folder_btn.setEnabled(enabled)
        self.add_model_file_btn.setEnabled(enabled)
        self.connect_prism_btn.setEnabled(enabled)
        self.model_search.setEnabled(enabled)
        self.model_select.setEnabled(enabled)
        self.device_select.setEnabled(enabled)
        self.ranking_policy_select.setEnabled(enabled)
        self.vague_hybrid_select.setEnabled(enabled)
        self.rank_diagnostics_btn.setEnabled(enabled)
        self.question_box.setEnabled(enabled)
        self.stop_btn.setEnabled(not enabled and
                                 (self.ask_worker is not None or self.search_worker is not None))
        if enabled and os.environ.get("SLR_DEV_DEMO") == "1":
            faulthandler.cancel_dump_traceback_later()

    def _refresh_retrieval_feedback(self):
        """Keep the GUI honest when semantic retrieval falls back to BM25."""
        warning = self.controller.get_last_retrieval_warning()
        if warning:
            self.append_system_message(warning)
        self.status_label.setText(
            f"Backend: {self.controller.get_backend_name()}   ·   "
            f"Retrieval: {self.controller.get_retrieval_mode()}   ·   "
            f"DB: {'SQLCipher' if self.controller.get_database_security_mode() == 'sqlcipher' else 'SQLite non cifrato'}"
        )

    def _render_chat(self):
        if not self._chat_entries:
            self.chat_history.setHtml(render_conversation([]))
            self.history_browser.setHtml(render_conversation([]))
            self._chat_placeholder_visible = True
            return
        self._chat_placeholder_visible = False
        entries = [(role, self.controller.redact_for_display(raw_text))
                   for role, raw_text in self._chat_entries]
        rendered = render_conversation(entries)
        self.chat_history.setHtml(rendered)
        self.history_browser.setHtml(rendered)
        scroll_bar = self.chat_history.verticalScrollBar()
        if scroll_bar is not None:
            scroll_bar.setValue(scroll_bar.maximum())

    def _render_sources(self, chunks, *, verified_refs=()):
        # Invalidate previously clickable references on each render.
        self._source_open_uris = set()
        cards = self.controller.get_source_cards(chunks)
        if cards is None:  # External legacy GUI adapter, for compatibility only.
            return self.controller.build_source_links(chunks) if chunks else "<i>Nessuna fonte trovata.</i>"
        if not cards:
            return "<i>Nessuna fonte trovata.</i>"
        from src.source_presentation import cited_card_refs
        verified = frozenset(verified_refs)
        blocks = [('<div style="color:#b0bbd4;padding:8px;">'
                   'Risultati candidati: il punteggio di ricerca NON certifica che '
                   'il passaggio sia pertinente o che supporti la risposta.</div>')]
        for card in cards:
            title = html.escape(card.label)
            if card.uri and not self.controller.is_sensitive_data_redaction_enabled():
                self._source_open_uris.add(card.uri)
                title = f'<a href="{html.escape(card.uri, quote=True)}" title="Apri documento originale">{title} &nbsp; ↗</a>'
            cited = cited_card_refs(card.reference, verified)
            label = ('Citata nella risposta · estratto verificato' if cited
                     else 'Candidata · non validata come prova della risposta')
            blocks.append(
                '<div style="padding:12px 8px;border-bottom:1px solid #343d56;">'
                f'<div style="color:{"#81dbce" if cited else "#a8b4d2"};font-size:11px;">{label}</div>'
                f'<b style="color:#e6eaff">{title}</b>'
                f'<div style="color:#9dadd0;font-size:11px;">{html.escape(card.reference)}</div>'
                f'<p style="color:#cdd7f1">{html.escape(card.excerpt)}</p></div>'
            )
        return "".join(blocks)

    def append_chat_message(self, role, text, color=None):
        self._chat_entries.append((str(role), str(text)))
        self._render_chat()

    def append_system_message(self, text):
        entry = ("Sistema", str(text))
        if self._chat_entries and self._chat_entries[-1] == entry:
            return
        self._chat_entries.append(entry)
        self._render_chat()

    def start_ask_worker(self, question):
        # A busy worker must never be replaced by another running QThread.
        if any(t is not None for t in (self.ask_thread, self.search_thread, self.update_thread)):
            return
        self.thinking_dots = 0
        self._ask_started = monotonic()
        self._partial_text = ""
        self.thinking_label.setText("Caricamento modello / generazione…")
        self.performance_label.setText("In attesa del primo output…")
        self.thinking_timer.start(400)

        self.ask_thread = QThread(self)
        self.ask_worker = AskWorker(self.controller, question)
        self.ask_worker.moveToThread(self.ask_thread)
        self.ask_thread.started.connect(self.ask_worker.run)
        self.ask_worker.delta.connect(self.on_ask_delta)
        self.ask_worker.reset.connect(self.on_ask_reset)
        self.ask_worker.finished.connect(self.on_ask_finished)
        self.ask_worker.error.connect(self.on_ask_error)
        self.ask_worker.cancelled.connect(self.on_ask_cancelled)
        for signal in (self.ask_worker.finished, self.ask_worker.error,
                       self.ask_worker.cancelled):
            signal.connect(self.ask_thread.quit)
        self.ask_thread.finished.connect(self.ask_worker.deleteLater)
        self.ask_thread.finished.connect(self.ask_thread.deleteLater)
        self.ask_thread.finished.connect(self.clear_ask_worker)
        self.set_interaction_enabled(False)
        self.ask_thread.start()

    def clear_ask_worker(self):
        self.ask_thread = None
        self.ask_worker = None
        self.thinking_timer.stop()
        self.stop_btn.setEnabled(False)
        self.set_interaction_enabled(True)
        if self._exit_when_idle and not any(thread is not None for thread in
                                           (self.ask_thread, self.search_thread, self.update_thread)):
            self.close()

    def ask_question(self):
        if any(t is not None for t in (self.ask_thread, self.search_thread, self.update_thread)):
            return
        question = self.question_box.toPlainText().strip()
        if not question:
            return
        self.append_chat_message("Tu", question)
        self.append_chat_message("AI", "")
        self.question_box.clear()
        if question != self._last_source_query:
            self._last_source_chunks = []
            self._last_source_query = ""
            self.sources_box.setHtml("<i>In attesa delle fonti della nuova domanda...</i>")
        self.start_ask_worker(question)

    def on_ask_delta(self, fragment):
        if self.ask_worker is not None and self.ask_worker.cancel_event.is_set():
            return
        self._partial_text += fragment
        if self._chat_entries and self._chat_entries[-1][0] == "AI":
            self._chat_entries[-1] = ("AI", self._partial_text)
            if monotonic() - self._last_paint > 0.07:
                self._render_chat()
                self._last_paint = monotonic()
        if self._ask_started is not None:
            elapsed = max(0.001, monotonic() - self._ask_started)
            self.performance_label.setText(
                f"Streaming · {len(self._partial_text)} caratteri · {elapsed:.1f} s · "
                f"{len(self._partial_text) / elapsed:.0f} caratteri/s (non token/s)"
            )

    def on_ask_reset(self):
        if self.ask_worker is not None and self.ask_worker.cancel_event.is_set():
            return
        # GPU -> CPU fallback: replace partial output rather than duplicate it.
        self._partial_text = ""
        if self._chat_entries and self._chat_entries[-1][0] == "AI":
            self._chat_entries[-1] = ("AI", "")
            self._render_chat()
        self.performance_label.setText("Nuovo tentativo di generazione locale")

    def cancel_generation(self):
        if self.ask_worker is not None:
            self.stop_btn.setEnabled(False)
            self.ask_worker.cancel()
            self.thinking_timer.stop()
            self.thinking_label.setText("Interruzione richiesta · attesa arresto sicuro…")
            self.performance_label.setText("In attesa della fine dell'operazione locale corrente")
        elif self.search_worker is not None:
            self.stop_btn.setEnabled(False)
            self.thinking_label.setText("Interruzione della ricerca…")
            self.search_worker.cancel()
        elif self.update_worker is not None:
            self.cancel_indexing()

    def _end_ask(self):
        self.thinking_timer.stop()
        self.thinking_label.setText("")
        # Runtime status is updated once when the worker actually exits.
        # Controls are re-enabled by clear_ask_worker AFTER QThread exits.

    def _terminal_report(self, response, chunks=(), *, verified_refs=(), metrics=None, status="completed"):
        if os.environ.get("SLR_TERMINAL_EXPORT") != "1":
            return
        question = next((entry for role, entry in reversed(self._chat_entries) if role == 'Tu'), '')
        try:
            if os.environ.get("SLR_DEV_DEMO") == "1":
                demo = (Path(__file__).resolve().parent.parent / "demo_docs").resolve()
                if Path(self.controller.get_documents_folder()).resolve() != demo:
                    return  # Do not export non-demo data in the automatic dev session.
            report = format_terminal_report(self.controller, question, response, chunks,
                                            verified_refs=verified_refs, metrics=metrics,
                                            status=status)
            print(report, flush=True)
            report_file = os.environ.get("SLR_REPORT_FILE")
            if report_file and os.environ.get("SLR_DEV_DEMO") == "1" and report.startswith("SLR_REPORT "):
                with Path(report_file).open("a", encoding="utf-8") as handle:
                    handle.write(report[len("SLR_REPORT "):] + "\n")
        except Exception:
            # Optional diagnostics must never prevent rendering a completed
            # answer, and failures must not disclose raw internal exceptions.
            try:
                print("SLR_REPORT export failed", flush=True)
            except OSError:
                pass

    def on_ask_finished(self, response, chunks, metrics):
        if self.ask_worker is not None and self.ask_worker.cancel_event.is_set():
            self.on_ask_cancelled()
            return
        self._end_ask()
        self._refresh_retrieval_feedback()
        verified_refs = ()
        if self._chat_entries and self._chat_entries[-1][0] == "AI":
            # Only quotes re-matched against local originals are shown.
            # Model-supplied quotes are never accepted as verified evidence.
            response = self.controller.verify_generated_quotations(response, chunks)
            cited = [int(x) for x in re.findall(r'\[F(\d+)\]', response)]
            question = next((entry for role, entry in reversed(self._chat_entries)
                             if role == 'Tu'), '')
            # An excerpt belongs in the answer appendix ONLY when the model
            # actually cited its F-number. All other retrieval candidates remain
            # inspectable in the source browser, not displayed as answer proofs.
            verified = self.controller.get_verified_evidence(
                chunks, query=question, max_quotes=5, cited_refs=cited,
                cited_only=True)
            verified_refs = tuple(item['ref'] for item in verified)
            if verified:
                masking = ('; dati sensibili mascherati' if
                           self.controller.is_sensitive_data_redaction_enabled() else '')
                evidence_text = ('\n\nEstratti verificati negli originali'
                                 f' (non convalida automatica di ogni affermazione{masking}):')
                for item in verified:
                    evidence_text += (f"\n[{item['ref']}] {item['source']} · {item['locator']}"
                                      f"\n«{item['quote']}»")
                response += evidence_text
            self._chat_entries[-1] = ("AI", response)
            self._render_chat()
        self._terminal_report(response, chunks, verified_refs=verified_refs, metrics=metrics)
        self._last_source_chunks = list(chunks)
        self._last_verified_refs = verified_refs
        self._last_source_query = ""
        self.sources_box.setHtml(self._render_sources(chunks, verified_refs=verified_refs))
        first = (f"{metrics.time_to_first_output_s:.2f} s"
                 if metrics.time_to_first_output_s is not None else "n/d")
        self.performance_label.setText(
            f"Completato · {metrics.elapsed_s:.2f} s · primo output {first} · "
            f"{metrics.output_chars} caratteri"
        )

    def on_ask_cancelled(self):
        self._end_ask()
        self._last_source_chunks = []
        self.sources_box.setHtml("<i>Generazione interrotta: fonti non confermate.</i>")
        if self._chat_entries and self._chat_entries[-1][0] == "AI":
            self._chat_entries[-1] = ("AI", self._partial_text + "\n[Generazione interrotta]")
            self._render_chat()
        self._terminal_report("Generazione interrotta", status="cancelled")
        self.performance_label.setText("Interrotta dall'utente; processo locale terminato")

    def on_ask_error(self, message):
        self._end_ask()
        self._refresh_retrieval_feedback()
        if self._chat_entries and self._chat_entries[-1][0] == "AI":
            self._chat_entries[-1] = ("AI", self._partial_text + "\n[Errore di generazione]")
            self._render_chat()
        self.append_system_message("Errore durante la generazione: " + message)
        if self._last_source_chunks:
            self.sources_box.setHtml(
                "<p><i>Inferenza fallita. Le seguenti fonti provengono dalla ricerca precedente, "
                "non sono una risposta confermata dal modello.</i></p>" +
                self._render_sources(self._last_source_chunks))
        else:
            self.sources_box.setHtml("<i>Generazione fallita; puoi comunque usare Cerca fonti.</i>")
        self._terminal_report("Errore di generazione", status="error")
        self.performance_label.setText("Inferenza non riuscita · la ricerca resta disponibile")

    def closeEvent(self, event):
        """Avoid QThread-destroyed-while-running on user window closure."""
        busy = any(thread is not None for thread in
                   (self.ask_thread, self.search_thread, self.update_thread))
        if busy:
            self._exit_when_idle = True
            self.cancel_generation()
            event.ignore()
        else:
            event.accept()

    def search_sources(self):
        self._launch_source_search(semantic_only=True)

    def search_similar_sources(self):
        self._launch_source_search(semantic_only=True)

    def _launch_source_search(self, *, semantic_only=False):
        if any(t is not None for t in (self.ask_thread, self.search_thread, self.update_thread)):
            return
        question = self.question_box.toPlainText().strip()
        if not question:
            return
        self.append_chat_message("Tu", question)
        self._search_question = question
        self._search_semantic = semantic_only
        self._search_ai_rerank = bool(semantic_only and self.semantic_ai_rerank.isChecked())
        self.question_box.clear()
        self.set_interaction_enabled(False)
        self.thinking_label.setText(
            ("Ricerca semantica + rivalutazione AI in corso..."
             if self._search_ai_rerank else "Ricerca adattiva in corso...")
            if semantic_only else "Ricerca fonti in corso...")
        self.sources_box.setHtml("<i>Ricerca fonti in corso...</i>")
        self.search_thread = QThread(self)
        self.search_worker = SearchWorker(
            self.controller, question, semantic_only=semantic_only,
            limit=int(self.semantic_result_count.currentData()),
            breadth="auto",
            rerank_with_ai=bool(semantic_only and self.semantic_ai_rerank.isChecked()))
        self.search_worker.moveToThread(self.search_thread)
        self.search_thread.started.connect(self.search_worker.run)
        self.search_worker.finished.connect(self.on_search_finished)
        self.search_worker.error.connect(self.on_search_error)
        self.search_worker.cancelled.connect(self.on_search_cancelled)
        self.search_worker.finished.connect(self.search_thread.quit)
        self.search_worker.error.connect(self.search_thread.quit)
        self.search_worker.cancelled.connect(self.search_thread.quit)
        self.search_thread.finished.connect(self.search_worker.deleteLater)
        self.search_thread.finished.connect(self.search_thread.deleteLater)
        self.search_thread.finished.connect(self.clear_search_worker)
        self.stop_btn.setEnabled(True)
        self.search_thread.start()

    def clear_search_worker(self):
        self.search_thread = None
        self.search_worker = None
        self.set_interaction_enabled(True)
        if self._exit_when_idle and not any(thread is not None for thread in
                                           (self.ask_thread, self.search_thread, self.update_thread)):
            self.close()

    def on_search_finished(self, chunks):
        if self.search_worker is not None and self.search_worker.cancel_event.is_set():
            self.on_search_cancelled()
            return
        self.thinking_label.setText("")
        self._refresh_retrieval_feedback()
        self._last_source_chunks = list(chunks)
        self._last_verified_refs = ()
        self._last_source_query = getattr(self, "_search_question", "")
        if chunks:
            self.sources_box.setHtml(self._render_sources(chunks))
            # A non-blocking follow-up for explicitly vague, genuinely tied
            # queries; never creates evidence, nor blocks the first results.
            clarify = self.controller.get_search_clarification(
                getattr(self, "_search_question", ""), chunks)
            if clarify:
                self.append_system_message(clarify)
            if getattr(self, "_search_semantic", False):
                self.append_system_message(
                    f"Ricerca adattiva: {len(chunks)} possibili corrispondenze "
                    "(affinità semantica, non certezza). Verifica le fonti."
                    + (" Rivalutazione locale richiesta." if self._search_ai_rerank else ""))
            else:
                self.append_system_message(f"Ricerca completata: {len(chunks)} fonti rilevanti.")
        else:
            self.sources_box.setHtml("<i>Nessuna fonte rilevante trovata.</i>")
            self.append_system_message(
                "Nessuna corrispondenza recuperata. "
                "Prova una descrizione più dettagliata o verifica i documenti indicizzati."
                if getattr(self, "_search_semantic", False) else
                "Ricerca completata: nessuna fonte sufficientemente rilevante.")

    def on_search_cancelled(self):
        self.thinking_label.setText("")
        self._last_source_chunks = []
        self._last_source_query = ""
        self.sources_box.setHtml("<i>Ricerca interrotta.</i>")
        self.append_system_message("Ricerca locale interrotta dall'utente.")

    def on_search_error(self, message):
        self.thinking_label.setText("")
        self._last_source_chunks = []
        self._last_source_query = ""
        self.sources_box.setHtml("<i>Errore durante la ricerca delle fonti.</i>")
        self.question_box.setPlainText(getattr(self, "_search_question", ""))
        self.append_system_message(f"Errore durante la ricerca delle fonti: {message}")

    def on_redaction_toggled(self, enabled):
        if not enabled and self.controller.is_sensitive_data_redaction_enabled():
            answer = QMessageBox.question(
                self,
                "Disattiva censura dati",
                "Disattivando la censura, chat, nomi file e anteprime possono mostrare dati sensibili. Continuare?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.redaction_btn.blockSignals(True)
                self.redaction_btn.setChecked(True)
                self.redaction_btn.blockSignals(False)
                return
        try:
            self.controller.set_sensitive_data_redaction(enabled)
        except Exception as exc:
            self.redaction_btn.blockSignals(True)
            self.redaction_btn.setChecked(not enabled)
            self.redaction_btn.blockSignals(False)
            QMessageBox.critical(self, "Censura dati", self.controller.redact_for_display(str(exc)))
            return
        self.update_redaction_view()

    def _update_home_folder_status(self):
        """Privacy-safe, short folder indicator shared by advanced/Home views."""
        folder = self.controller.get_documents_folder()
        private = self.controller.is_sensitive_data_redaction_enabled()
        shown = "Cartella locale" if private else (Path(folder).name or folder)
        mode, entries = self.controller.get_selected_document_sources()
        scope = (f"{len(entries)} fonti selezionate" if mode == "selected"
                 else "tutti i documenti")
        self.home_folder_status.setText(f"{shown} · {scope}")
        self.home_folder_status.setToolTip("Percorso nascosto" if private else folder)

    def update_redaction_view(self):
        active = self.controller.is_sensitive_data_redaction_enabled()
        self.redaction_btn.blockSignals(True)
        self.redaction_btn.setChecked(active)
        self.redaction_btn.blockSignals(False)
        self.redaction_btn.setText(f"Privacy: {'ATTIVA' if active else 'DISATTIVA'}")
        self.redaction_btn.setToolTip("Censura dati sensibili nella visualizzazione")
        # The home summary must obey the same privacy toggle as the document page.
        self._update_home_folder_status()
        self.refresh_source_selection()
        if active:
            self.redaction_btn.setToolTip("Nasconde identificatori sensibili solo nella visualizzazione. I dati originali locali non vengono modificati.")
            self.folder_path.setText("[PERCORSO DOCUMENTI NASCOSTO]")
        else:
            self.redaction_btn.setToolTip("La visualizzazione può mostrare dati sensibili e nomi file originali.")
            self.folder_path.setText(self.controller.get_documents_folder())
        for label, prefix, raw in self._privacy_bound_labels:
            label.setText(prefix + self.controller.redact_for_display(raw))
        self._render_chat()
        if self._last_source_chunks:
            self.sources_box.setHtml(self._render_sources(self._last_source_chunks,
                                                          verified_refs=getattr(self, "_last_verified_refs", ())))
        else:
            self._source_open_uris = set()

    def show_diagnostics(self):
        try:
            report = self.controller.get_diagnostics()
        except Exception:
            QMessageBox.warning(self, "Test sistema", "Diagnostica non disponibile.")
            return
        core = report.get("readiness", {}).get("core", {})
        rag = report.get("readiness", {}).get("rag", {})
        database = report.get("database", {})
        models = report.get("models", {})
        text = (
            f"Core: {'PRONTO' if core.get('ready') else 'NON PRONTO'}\n"
            f"RAG: {'PRONTO' if rag.get('ready') else 'NON PRONTO'}\n"
            f"Database: {database.get('mode', 'unknown')} / {database.get('file_kind', 'unknown')}\n"
            f"Modelli generativi: {models.get('generation_count', 0)} "
            f"(archivio locale: {models.get('installed_store_count', 0)})\n"
            f"Modelli embedding: {models.get('embedding_count', 0)}\n"
            f"Censura UI: {'ATTIVA' if report.get('presentation', {}).get('redaction_enabled', True) else 'DISATTIVA'}\n"
            f"Warning configurazione: {report.get('settings_warning_count', 0)}\n"
            f"Memoria documentale (ultima ricerca): "
            f"{self.controller.get_document_memory_status().get('state', 'non_eseguita')}\n"
            f"Diagnostica memoria (fase/codice): "
            f"{self.controller.get_document_memory_status().get('phase', '-') or '-'} / "
            f"{self.controller.get_document_memory_status().get('reason', '-') or '-'}"
        )
        QMessageBox.information(self, "Test sistema", text)
        if getattr(sys, "frozen", False):
            from src.config import APP_ROOT
            if (APP_ROOT / "PUBLIC_RELEASE.json").is_file() and QMessageBox.question(
                self, "Integrità del pacchetto",
                "Vuoi verificare tutti i file con SHA-256? Può richiedere alcuni secondi. "
                "Il controllo confronta i file con quelli originali, comprese eventuali "
                "librerie Qt sostituite volontariamente. Non modifica alcun file."
            ) == QMessageBox.StandardButton.Yes:
                from src.portable_integrity import verify_portable_integrity
                from src.startup_progress_0289 import run_visible
                try:
                    run_visible(QApplication.instance(), "Verifica SHA-256 completa…",
                                lambda: verify_portable_integrity(APP_ROOT))
                except Exception as exc:
                    QMessageBox.warning(self, "Integrità del pacchetto", str(exc))
                else:
                    QMessageBox.information(self, "Integrità del pacchetto", "Tutti i file corrispondono al manifest originale.")

    def animate_thinking(self):
        if self.ask_worker is not None and self.ask_worker.cancel_event.is_set():
            return
        self.thinking_dots = (self.thinking_dots + 1) % 4
        label = "AI sta pensando"
        if self._managed_bonsai:
            runtime = self.controller.selected_runtime_name()
            if "caricamento" in runtime:
                label = runtime
            elif " · pronto" in runtime:
                label = "Generazione su " + self.controller.get_last_execution_device()
        self.thinking_label.setText(label + ("." * self.thinking_dots))

    def cancel_indexing(self):
        if self.update_worker is not None:
            self.update_worker.cancel()
            self.cancel_index_btn.setEnabled(False)
            self.index_global_stop.setEnabled(False)
            self.stop_btn.setEnabled(False)
            self._set_index_phase("Interruzione richiesta · attesa arresto sicuro…")

    def _set_index_phase(self, text):
        self.index_progress_phase.setText(text)
        self.index_global_status.setText(text)

    def _set_index_controls(self, active):
        self.index_global_stop.setVisible(active)
        self.index_global_status.setVisible(active)
        self.index_global_stop.setEnabled(active)
        self.cancel_index_btn.setEnabled(active)
        self.stop_btn.setEnabled(active)
        self.stop_btn.setText("Interrompi indicizzazione" if active else "Interrompi")
        self.stop_btn.setToolTip("Richiedi l'arresto sicuro dell'indicizzazione" if active
                                 else "Termina il processo locale e conserva il testo già ricevuto")

    def start_update_worker(self):
        if any(t is not None for t in (self.ask_thread, self.search_thread, self.update_thread)):
            return
        self.set_interaction_enabled(False)
        self.update_btn.setText("Indicizzazione in corso...")
        self.update_progress.setVisible(True)
        self.update_progress.setRange(0, 0)
        self._index_eta_state = None
        self._set_index_phase("Scansione documenti...")
        self.home_index_btn.setText("Indicizzazione...")
        self._home_index_state = "Indicizzazione in corso"
        self._update_home_folder_status()

        self.update_thread = QThread(self)
        self.update_worker = UpdateWorker(self.controller)
        self._set_index_controls(True)
        self.update_worker.moveToThread(self.update_thread)
        self.update_thread.started.connect(self.update_worker.run)
        self.update_worker.finished.connect(self.on_update_finished)
        self.update_worker.progress.connect(self.on_index_progress)
        self.update_worker.error.connect(self.on_update_error)
        self.update_worker.cancelled.connect(self.on_update_cancelled)
        self.update_worker.cancelled.connect(self.update_thread.quit)
        self.update_worker.finished.connect(self.update_thread.quit)
        self.update_worker.error.connect(self.update_thread.quit)
        self.update_thread.finished.connect(self.update_worker.deleteLater)
        self.update_thread.finished.connect(self.update_thread.deleteLater)
        self.update_thread.finished.connect(self.clear_update_worker)
        self.update_thread.start()

    def on_index_progress(self, done, total, phase):
        if self.update_worker is not None and self.update_worker.cancel_event.is_set():
            return
        semantic = phase.startswith("semantica: ")
        unit = "file" if phase == "estrazione" else "rappresentazioni" if semantic else "chunk"
        measured = (phase in ("estrazione", "embedding") or semantic) and total > 0
        if not measured:
            self._index_eta_state = None
            self._set_index_phase(f"{phase.capitalize()} in corso...")
            self.update_progress.setRange(0, 0)
            return
        done = max(0, min(done,total))
        if phase == "embedding":
            self._set_index_phase(f"Embedding: {done}/{total} chunk")
            self.update_progress.setRange(0,total)
            self.update_progress.setValue(done)
            return
        # The semantic denominator is fixed once extraction and rebuilding end.
        # ETA is an empirical estimate, not a weighted measure of CPU/GPU work.
        key = ("semantica" if semantic else phase, total)
        now = monotonic()
        state = getattr(self, "_index_eta_state", None)
        if state is None or state[0] != key or done < state[2]:
            state = (key, now, done)
            self._index_eta_state = state
        elapsed = now-state[1]
        advanced = done-state[2]
        eta = "ETA in calcolo"
        if done == total:
            eta = "completato"
        elif advanced > 0 and elapsed >= 0.5:
            seconds = int((total-done)*elapsed/advanced + 0.5)
            eta = f"ETA ~{seconds//60}m {seconds%60:02d}s"
        scope = "totale semantico" if semantic else "fase"
        self._set_index_phase(f"{phase.capitalize()}: {done}/{total} {unit} · {100*done/total:.1f}% ({scope}) · {eta}")
        self.update_progress.setRange(0,total)
        self.update_progress.setValue(done)

    def clear_update_worker(self):
        self.update_thread = None
        self.update_worker = None
        self._set_index_controls(False)
        self.set_interaction_enabled(True)
        if self._exit_when_idle and not any(thread is not None for thread in
                                           (self.ask_thread, self.search_thread, self.update_thread)):
            self.close()

    def update_db(self):
        self.start_update_worker()

    def clear_local_index(self):
        answer = QMessageBox.question(
            self,
            "Pulisci indice locale",
            "Eliminare chunk, embedding e stato di indicizzazione locali? I documenti originali non verranno modificati.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.controller.clear_local_index()
        except Exception as exc:
            self.append_system_message(f"Errore durante la pulizia dell'indice: {exc}")
            return
        self._last_source_chunks = []
        self._last_source_query = ""
        self._source_open_uris = set()
        self.sources_box.setHtml("<i>Indice locale cancellato.</i>")
        self.append_system_message("Indice locale cancellato. I documenti originali non sono stati modificati.")
        self._home_index_state = "Indice svuotato: premi Indicizza"
        self._update_home_folder_status()

    def on_update_finished(self, changes):
        if self.update_worker is not None and self.update_worker.cancel_event.is_set():
            self.on_update_cancelled()
            return
        self.cancel_index_btn.setEnabled(False)
        self.index_global_stop.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.update_progress.setVisible(False)
        self._set_index_phase("Completato")
        self.update_btn.setText("Aggiorna database documenti")
        self.home_index_btn.setText("Indicizza")
        # The index may have different chunk IDs or content after reindexing.
        # Never resurrect stale previews when redaction is toggled later.
        self._last_source_chunks = []
        self._last_source_query = ""
        self._source_open_uris = set()
        self.sources_box.setHtml("<i>Indice aggiornato. Esegui una nuova ricerca per visualizzare le fonti.</i>")
        errors = self.controller.get_last_index_errors()
        counts = {}
        for change, _ in changes:
            counts[change] = counts.get(change, 0) + 1
        summary = ", ".join(f"{key}: {counts[key]}" for key in sorted(counts))
        message = (f"Indicizzazione completata: {len(changes)} file ({summary})." if changes
                   else "Indicizzazione completata: nessun documento modificato.")
        if errors:
            self._set_index_phase("Completato con problemi · ripetere aggiornamento")
            message += f" Problemi: {len(errors)}. Controlla la pagina Fonti."
        # Never insert thousands of paths and error messages into the chat.
        self.append_system_message(message)
        self._home_index_state = ("Indice parziale · ripetere aggiornamento" if errors else
                                  f"Indice aggiornato ({len(changes)} modifiche)" if changes else "Indice gia' aggiornato")
        if hasattr(self.controller, "get_last_index_profile"):
            profile = self.controller.get_last_index_profile()
            if profile:
                self.index_profile_label.setText(
                    f"File elaborati: {profile.get('processed', 0)} · "
                    f"Scansione: {profile.get('scan_seconds', 0):.2f}s · "
                    f"Estrazione: {profile.get('extraction_seconds', 0):.2f}s · "
                    f"BM25: {profile.get('refresh_seconds', 0):.2f}s · "
                    f"Embedding: {profile.get('embedding_seconds', 0):.2f}s · "
                    f"Totale: {profile.get('total_seconds', 0):.2f}s"
                )
        self._update_home_folder_status()

    def on_update_cancelled(self):
        self.cancel_index_btn.setEnabled(False)
        self.index_global_stop.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.update_progress.setVisible(False)
        self._set_index_phase("Interrotta")
        self.update_btn.setText("Aggiorna database documenti")
        self.home_index_btn.setText("Indicizza")
        self._last_source_chunks = []
        self._last_source_query = ""
        self._last_verified_refs = ()
        self._source_open_uris = set()
        self.sources_box.setHtml("<i>Indicizzazione interrotta. Aggiorna per riprendere.</i>")
        self.index_profile_label.setText("Ultima indicizzazione: interrotta")
        self.append_system_message("Indicizzazione interrotta. I file già elaborati restano indicizzati; aggiorna per riprendere.")
        self._home_index_state = "Indicizzazione interrotta"
        self._update_home_folder_status()

    def on_update_error(self, message):
        self.cancel_index_btn.setEnabled(False)
        self.index_global_stop.setEnabled(False)
        self.stop_btn.setEnabled(False)
        self.update_progress.setVisible(False)
        self._set_index_phase("Interrotto: controlla gli errori")
        self.update_btn.setText("Aggiorna database documenti")
        self.home_index_btn.setText("Indicizza")
        self._last_source_chunks = []
        self.sources_box.setHtml("<i>Aggiornamento non completato: ripeti la ricerca.</i>")
        self.append_system_message(f"Errore durante l'aggiornamento del database: {message}")
        self._home_index_state = "Aggiornamento non completato"
        self._update_home_folder_status()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Seleziona cartella documenti",
            self.controller.get_documents_folder(),
        )
        if not folder:
            return
        try:
            self.controller.set_documents_folder(folder)
        except Exception as exc:
            QMessageBox.warning(self, "Cartella documenti", self.controller.redact_for_display(str(exc)))
            return
        self._last_source_chunks = []
        self.update_redaction_view()
        self.sources_box.setHtml("<i>Cartella documenti aggiornata. Reindicizza per usare il nuovo contenuto.</i>")
        self.append_system_message("Cartella documenti aggiornata. Premi 'Aggiorna database documenti' per reindicizzare.")
        self._home_index_state = "Cartella cambiata: premi Indicizza"
        self._update_home_folder_status()
        self.refresh_source_selection()

    def refresh_source_selection(self):
        if not hasattr(self.controller, "get_selected_document_sources"):
            self.doc_selected_sources.addItem("Biblioteca principale", None)
            return
        mode, entries = self.controller.get_selected_document_sources()
        self.doc_selected_sources.blockSignals(True)
        self.doc_selected_sources.clear()
        reason = getattr(self.controller, 'source_reselection_message', lambda: '')()
        if reason and not entries:
            self.doc_selected_sources.addItem(reason, None)
        elif mode == "all":
            self.doc_selected_sources.addItem("Tutti i PDF, TXT e DOCX della cartella", None)
        else:
            for index, (relative, kind) in enumerate(entries, 1):
                label = (f"Sorgente {index}" if self.controller.is_sensitive_data_redaction_enabled()
                         else f"{'Cartella' if kind == 'dir' else 'File'}: {relative}")
                self.doc_selected_sources.addItem(label, relative)
            if not entries:
                self.doc_selected_sources.addItem("Nessuna sorgente: aggiungi una cartella o un file", None)
        self.doc_selected_sources.blockSignals(False)
        if hasattr(self, "ask_btn"):
            self._update_ask_button_state()

    def add_source_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Aggiungi sottocartella", self.controller.get_documents_folder())
        if not folder:
            return
        try:
            self.controller.add_document_source(folder)
        except Exception as exc:
            QMessageBox.warning(self, "Selezione fonti", self.controller.redact_for_display(str(exc)))
            return
        self.refresh_source_selection()
        self._home_index_state = "Selezione modificata: indicizza dal pannello Fonti"

    def add_source_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Aggiungi file", self.controller.get_documents_folder(),
                                                 "Documenti (*.pdf *.txt *.docx)")
        for path in paths:
            try:
                self.controller.add_document_source(path)
            except Exception as exc:
                QMessageBox.warning(self, "Selezione fonti", self.controller.redact_for_display(str(exc)))
        self.refresh_source_selection()
        self._home_index_state = "Selezione modificata: indicizza dal pannello Fonti"

    def remove_selected_source(self):
        rel = self.doc_selected_sources.itemData(self.doc_selected_sources.currentIndex())
        if rel is None:
            return
        self.controller.remove_document_source(rel)
        self.refresh_source_selection()
        self._home_index_state = "Selezione modificata: indicizza dal pannello Fonti"

    def use_all_sources(self):
        reason = getattr(self.controller, 'source_reselection_message', lambda: '')()
        if reason and QMessageBox.question(self, 'Selezione fonti',
                'Autorizzare esplicitamente tutti i documenti della cartella attuale?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.controller.use_all_document_sources()
        except Exception as exc:
            QMessageBox.warning(self, 'Selezione fonti', self.controller.redact_for_display(str(exc)))
            return
        self.refresh_source_selection()
        self._home_index_state = "Tutti i documenti: indicizza dal pannello Fonti"

    def _load_model_entries(self):
        if hasattr(self.controller, "get_model_entries"):
            return self.controller.get_model_entries()
        return [{"id": model, "label": model, "source": "Backend"}
                for model in self.controller.get_models()]

    def on_model_selected(self, index):
        if index < 0:
            return
        identifier = self.model_select.itemData(index)
        if identifier is None:
            return
        try:
            self.controller.set_model(str(identifier))
        except Exception as exc:
            QMessageBox.warning(self, "Selezione modello", self.controller.redact_for_display(str(exc)))
            self.filter_models(self.model_search.text())
            return
        self.selected_model_id = str(identifier)
        self._sync_home_model_select()
        self._update_ask_button_state()

    def on_home_model_selected(self, index):
        """Select a model from home using exactly the advanced selector's API."""
        if index < 0:
            return
        identifier = self.home_model_select.itemData(index)
        if identifier is None or identifier == self.selected_model_id:
            return
        try:
            self.controller.set_model(str(identifier))
        except Exception as exc:
            QMessageBox.warning(self, "Selezione modello", self.controller.redact_for_display(str(exc)))
            self._sync_home_model_select()
            return
        self.selected_model_id = str(identifier)
        # An advanced-page filter must never hide a model chosen from Home.
        self.model_search.setText("")
        self.filter_models("")
        self._update_ask_button_state()

    def _sync_home_model_select(self):
        """A single catalog/selected ID, even after external GGUF imports."""
        self.home_model_select.blockSignals(True)
        try:
            self.home_model_select.clear()
            for entry in self.all_model_entries:
                self.home_model_select.addItem(entry["label"], userData=entry["id"])
            current = next((i for i, entry in enumerate(self.all_model_entries)
                            if entry["id"] == self.selected_model_id), -1)
            self.home_model_select.setCurrentIndex(current)
        finally:
            self.home_model_select.blockSignals(False)

    def update_runtime_display(self):
        runtime = self.controller.selected_runtime_name() if hasattr(self.controller, "selected_runtime_name") else "llama.cpp"
        prism = self.controller.get_prism_status() if hasattr(self.controller, "get_prism_status") else {"found": False}
        if self._managed_bonsai:
            self.active_runtime_label.setText(f"Runtime selezionato: {runtime}")
        elif runtime.startswith("PrismML"):
            detail = "rilevato" if prism.get("found") else "mancante: premi Collega Prism"
            fallback = " · alternativa a llama.cpp standard" if "fallback" in runtime else ""
            self.active_runtime_label.setText(f"Runtime selezionato: PrismML ({detail}{fallback})")
        else:
            self.active_runtime_label.setText("Runtime selezionato: llama.cpp standard")
        mode = getattr(self.controller, "get_execution_device", lambda: "auto")()
        messages = {
            "auto": "Auto: usa CPU/RAM quando NVIDIA non è disponibile o la VRAM è insufficiente.",
            "gpu": "GPU forzata: la VRAM deve essere sufficiente; nessun fallback automatico.",
            "cpu": "CPU/RAM: offload GPU disattivato (ngl=0). La generazione può essere più lenta.",
        }
        if hasattr(self, "hero_model_label"):
            chosen = self.controller.get_selected_model()
            found = next((entry for entry in self.all_model_entries if entry["id"] == chosen), None)
            model_name = found["label"] if found else "Nessun modello selezionato"
            self.hero_model_label.setText(f"MODELLO ATTIVO  ·  {model_name}")
        if hasattr(self, "home_runtime_status"):
            self.home_runtime_status.setText(f"Motore: {runtime}  ·  Hardware: {mode.upper()}  ·  Gestione avanzata in Motore AI")
        if hasattr(self, "device_status_label"):
            last = getattr(self.controller, "get_last_execution_device", lambda: "non avviato")()
            details = messages.get(mode, messages["auto"])
            if last != "non avviato":
                details += f" · Ultima esecuzione: {last}"
            self.device_status_label.setText(details)

    def choose_prism_executable(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleziona il llama-cli.exe dell'installazione PrismML", "",
            "Eseguibile Prism (llama-cli.exe);;Tutti i file (*)",
        )
        if not path:
            return
        answer = QMessageBox.question(
            self, "Autorizza runtime PrismML",
            "Verrà utilizzato un eseguibile esterno già installato sul PC. "
            "Usalo solo se proviene da PrismML ed è attendibile. "
            "SimpleLocalRag ne registrerà l'impronta SHA-256 per rilevare modifiche successive. Continuare?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.controller.configure_prism_executable(path)
        except Exception as exc:
            QMessageBox.warning(self, "Runtime Prism", self.controller.redact_for_display(str(exc)))
            return
        self.append_system_message("PrismML collegato e hash locale registrato. Nessun download effettuato.")
        self._update_ask_button_state()

    def choose_model_file(self):
        model_file, _ = QFileDialog.getOpenFileName(
            self, "Seleziona un file GGUF locale", "", "Modelli GGUF (*.gguf);;Tutti i file (*)")
        if not model_file:
            return
        try:
            model_id = self.controller.add_model_file(model_file)
        except Exception as exc:
            QMessageBox.warning(self, "File GGUF", self.controller.redact_for_display(str(exc)))
            return
        # Opening a GGUF in Home should also activate it, not merely register it.
        try:
            self.controller.set_model(str(model_id))
        except Exception as exc:
            QMessageBox.warning(self, "File GGUF", self.controller.redact_for_display(str(exc)))
        self.model_search.setText("")
        self.refresh_models()
        self.append_system_message("Modello GGUF aggiunto senza copia. Controlla il modello attivo nella Home.")
        # Keep selection consistent even when the current filter hides the new file.
        if model_id not in self.all_models:
            QMessageBox.warning(self, "File GGUF", "Il modello non e disponibile come LLM generativo.")

    def scan_local_models(self):
        """Explicit user action: discover GGUF paths and optional legacy archives.

        Automatic startup scanning stays limited to authorized locations; an
        explicit click may include a pre-existing local model archive. No daemon
        or downloaded model is required, and this never copies model weights.
        """
        if self._managed_bonsai:
            return  # fixed public model; no legacy archive scanning
        archive_count = 0
        try:
            archive_count = self.controller.import_existing_local_archive()
        except Exception:
            # A malformed/inaccessible optional archive must not hide other GGUFs.
            QMessageBox.warning(
                self, "Scansione modelli",
                "Impossibile leggere un archivio GGUF locale. "
                "La scansione delle cartelle autorizzate resta disponibile.",
            )
        # A previous search filter must not make a successful scan look empty.
        self.model_search.clear()
        self.refresh_models()
        total = len(self.all_model_entries)
        self.append_system_message(
            f"Scansione completata: {total} modelli locali, "
            f"di cui {archive_count} da archivio preesistente. "
            "Nessun servizio esterno avviato e nessun modello copiato."
        )
        if not total:
            QMessageBox.information(
                self, "Nessun modello GGUF trovato",
                "Scegli un file .gguf con 'Apri file GGUF' oppure "
                "la sua cartella con 'Aggiungi cartella GGUF'.",
            )

    def import_local_archive(self):
        # Opt-in, read-only and offline. Do not scan archives on startup.
        try:
            count = self.controller.import_existing_local_archive()
        except Exception:
            QMessageBox.warning(self, "Archivio modelli", "Impossibile leggere l'archivio locale selezionato.")
            return
        self.refresh_models()
        if count:
            self.append_system_message(
                f"Importati {count} GGUF dall'archivio locale, senza servizi o copie di file."
            )
        else:
            QMessageBox.information(
                self, "Archivio modelli",
                "Nessun archivio GGUF compatibile trovato. Puoi scegliere qualsiasi file "
                ".gguf con 'Apri file GGUF', oppure una cartella con 'Aggiungi cartella GGUF'."
            )

    def choose_models_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Aggiungi cartella con GGUF (anche sottocartelle)")
        if not folder:
            return
        try:
            count = self.controller.add_model_directory(folder)
        except Exception as exc:
            QMessageBox.warning(self, "Cartella modelli", self.controller.redact_for_display(str(exc)))
            return
        self.refresh_models()
        self.append_system_message(f"Scansione locale completata: {count} modelli individuati. Nessun file copiato.")

    def refresh_models(self):
        self.all_model_entries = self._load_model_entries()
        self.all_models = [entry["id"] for entry in self.all_model_entries]
        self.selected_model_id = self.controller.get_selected_model()
        self.filter_models(self.model_search.text())
        self._update_ask_button_state()

    def filter_models(self, text):
        current = self.selected_model_id
        search = text.strip().casefold()
        filtered = [entry for entry in self.all_model_entries
                    if search in entry["label"].casefold() or search in entry["source"].casefold()]
        self.model_select.blockSignals(True)
        self.model_select.clear()
        for entry in filtered:
            self.model_select.addItem(entry["label"], userData=entry["id"])
        selected_index = next((i for i, entry in enumerate(filtered) if entry["id"] == current), -1)
        self.model_select.setCurrentIndex(selected_index)
        self.model_select.blockSignals(False)
        self._sync_home_model_select()
        self.model_count_label.setText(f"{len(filtered)} / {len(self.all_model_entries)} modelli locali")
        if not self.all_model_entries:
            self.model_count_label.setText("0 modelli: apri GGUF o importa archivio locale")

    def open_source_link(self, url):
        # Qt never opens arbitrary URL from a document-derived QTextBrowser.
        uri = bytes(url.toEncoded()).decode("ascii") if hasattr(url, "toEncoded") else str(url)
        if (self.controller.is_sensitive_data_redaction_enabled() or
                uri not in getattr(self, "_source_open_uris", set())):
            QMessageBox.warning(self, "Apri fonte", "Collegamento non autorizzato. Riavvia la ricerca con la censura disattivata.")
            return
        try:
            approved = self.controller.authorize_source_open(uri)
        except (ValueError, PermissionError, OSError) as exc:
            QMessageBox.warning(self, "Apri fonte", self.controller.redact_for_display(str(exc)))
            return
        if approved != uri:
            QMessageBox.warning(self, "Apri fonte", "Il riferimento alla fonte è cambiato. Ripeti la ricerca.")
            return
        if not QDesktopServices.openUrl(url):
            QMessageBox.warning(self, "Apri fonte", "Nessuna applicazione è riuscita ad aprire il file locale.")


def start_ui(controller, app=None, on_visible=None):
    app = app or QApplication(sys.argv)
    app.setStyleSheet(THEME)
    window = RAGWindow(controller)
    window.show()
    if on_visible is not None:
        QTimer.singleShot(0, on_visible)
    if os.environ.get("SLR_DEV_DEMO") == "1":
        faulthandler.cancel_dump_traceback_later()
        print("DEV: finestra aperta; indicizzazione automatica demo", flush=True)
        # Schedule through the existing worker, after the window becomes visible.
        window._navigate_to("documents")
        QTimer.singleShot(0, window.start_update_worker)
    return app.exec()
