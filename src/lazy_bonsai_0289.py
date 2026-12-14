"""Defer hardware admission, asset hashing and server startup to the first question."""
from pathlib import Path
from threading import RLock
from time import perf_counter

from src.bonsai_hardware_091 import validate_mode
from src.rc_bonsai_pin_0287 import PIN
from src.streaming_process import GenerationCancelled, GenerationTimedOut


class LazyBonsaiBackend:
    context_size = 16384
    max_tokens = 1024
    structured_judges_0261 = False

    def __init__(self, base, *, factory, mode='auto'):
        self.model_path = Path(base).resolve() / 'models' / 'bonsai25-gguf' / '27B' / PIN['model']['name']
        self._factory = factory
        self._backend = None
        self._active_mode = None
        self._lock = RLock()
        self._closed = False
        self.inference_device = validate_mode(mode)
        self.loading_device = None
        self.initialization_seconds = None

    @property
    def _active_backend(self):
        return self._backend if self._active_mode == self.inference_device else None

    @property
    def ready(self):
        backend = self._active_backend
        return backend is not None and backend.ready

    @property
    def last_device(self):
        backend = self._active_backend
        return backend.last_device if backend is not None else 'non avviato'

    def set_execution_device(self, mode):
        # The GUI disables this control during work. The next worker closes the
        # old child, avoiding native process waits on the UI thread.
        validate_mode(mode)
        with self._lock:
            if self._closed:
                raise RuntimeError('Sessione Bonsai chiusa')
            self.inference_device = mode

    def list_models(self):
        return [str(self.model_path)] if not self._closed else []

    def model_entries(self):
        return [{'id': m, 'label': 'Bonsai 2.5 27B (MTP OFF)', 'source': 'API locale gestita'} for m in self.list_models()]

    def selected_runtime(self, model=None):
        backend = self._active_backend
        if backend is not None and backend.ready:
            reason = getattr(backend, 'fallback_reason', None)
            status = f'Bonsai 2.5 · {backend.last_device} · pronto · MTP OFF'
            return f'{status} · {reason}' if reason else status
        if self.loading_device:
            return f'Bonsai 2.5 · caricamento {self.loading_device}'
        return 'Bonsai 2.5 · avvio alla prima richiesta · MTP OFF'

    def generation_blocker(self, model=None):
        if self._closed:
            return 'Sessione Bonsai chiusa.'
        backend = self._active_backend
        if backend is not None:
            return backend.generation_blocker(model)
        try:
            if not self.model_path.is_file() or self.model_path.stat().st_size != PIN['model']['size']:
                return 'Modello Bonsai mancante o incompleto. Riavvia per la configurazione.'
        except OSError:
            return 'Modello Bonsai non accessibile.'
        return None

    def _set_loading_device(self, device):
        self.loading_device = device

    def _close_backend(self):
        if self._backend is not None:
            self._backend.close()
            self._backend = None
            self._active_mode = None

    def _ensure(self, cancel_event):
        if self._closed:
            raise RuntimeError('Sessione Bonsai chiusa')
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
        if self._active_backend is not None:
            return self._active_backend
        self._close_backend()
        start = perf_counter()
        self.initialization_seconds = None
        try:
            backend = self._factory(mode=self.inference_device, cancel_event=cancel_event,
                                    on_device=self._set_loading_device)
            try:
                models = backend.list_models()
                if len(models) != 1 or Path(models[0]).resolve() != self.model_path.resolve():
                    raise RuntimeError('Modello Bonsai non corrispondente al catalogo')
                if not backend.ready:
                    raise RuntimeError('Preflight Bonsai non completato')
                if cancel_event is not None and cancel_event.is_set():
                    raise GenerationCancelled()
                self._backend = backend
                self._active_mode = self.inference_device
                self.initialization_seconds = round(perf_counter() - start, 3)
                return backend
            except BaseException:
                backend.close()
                raise
        finally:
            self.loading_device = None

    def generate_stream(self, prompt, model=None, **kwargs):
        if model is not None and Path(model).resolve() != self.model_path.resolve():
            raise RuntimeError('Modello non supportato dalla release pubblica')
        with self._lock:
            backend = self._ensure(kwargs.get('cancel_event'))
            try:
                return backend.generate_stream(prompt, backend.list_models()[0], **kwargs)
            except (GenerationCancelled, GenerationTimedOut):
                self._close_backend()
                raise

    def runtime_metrics(self):
        with self._lock:
            backend = self._active_backend
            return backend.runtime_metrics() if backend is not None else {}

    def generate(self, prompt, model=None):
        return self.generate_stream(prompt, model)

    def close(self):
        with self._lock:
            self._closed = True
            self._close_backend()


def create_interactive_backend(root, *, mode=None):
    from functools import partial
    from src.config import INFERENCE_DEVICE
    from src.owned_bonsai_0287 import create_backend

    base = Path(root) / 'models' / 'bonsai'
    return LazyBonsaiBackend(base, mode=INFERENCE_DEVICE if mode is None else mode,
                            factory=partial(create_backend, root, portable=True))
