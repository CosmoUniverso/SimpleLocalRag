"""Interactive public startup adapter. The validated owned backend is untouched.
All runtime/model verification and preflight still precede the first inference.
"""
from pathlib import Path
from threading import RLock
from time import perf_counter

from src.rc_bonsai_pin_0287 import PIN
from src.streaming_process import GenerationCancelled


class LazyBonsaiBackend:
    context_size = 16384
    max_tokens = 1024
    inference_device = 'gpu'
    structured_judges_0261 = False

    def __init__(self, base, *, factory):
        self.model_path = Path(base).resolve() / 'models' / 'bonsai25-gguf' / '27B' / PIN['model']['name']
        self._factory = factory
        self._backend = None
        self._lock = RLock()
        self._closed = False
        self.initialization_seconds = None

    @property
    def ready(self):
        return self._backend is not None and self._backend.ready

    @property
    def last_device(self):
        return self._backend.last_device if self._backend is not None else 'non avviato'

    def list_models(self):
        # Catalog only: never claim cryptographic validation before preflight.
        return [str(self.model_path)] if not self._closed else []

    def model_entries(self):
        return [{'id': m, 'label': 'Bonsai 2.5 27B (MTP OFF)', 'source': 'API locale gestita'} for m in self.list_models()]

    def selected_runtime(self, model=None):
        return 'Bonsai API locale (MTP OFF)' + (' · pronto' if self.ready else ' · avvio alla prima richiesta')

    def generation_blocker(self, model=None):
        if self._closed:
            return 'Sessione Bonsai chiusa.'
        if self._backend is not None:
            return self._backend.generation_blocker(model)
        try:
            if not self.model_path.is_file() or self.model_path.stat().st_size != PIN['model']['size']:
                return 'Modello Bonsai mancante o incompleto. Riavvia per la configurazione.'
        except OSError:
            return 'Modello Bonsai non accessibile.'
        return None

    def _ensure(self, cancel_event=None):
        with self._lock:
            if self._closed:
                raise RuntimeError('Sessione Bonsai chiusa')
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled()
            if self._backend is None:
                start = perf_counter()
                backend = self._factory()  # original full pin, ownership, VRAM and API checks
                try:
                    models = backend.list_models()
                    if len(models) != 1 or Path(models[0]).resolve() != self.model_path.resolve():
                        raise RuntimeError('Modello Bonsai non corrispondente al catalogo')
                    if not backend.ready:
                        raise RuntimeError('Preflight Bonsai non completato')
                    self._backend = backend
                    self.initialization_seconds = round(perf_counter() - start, 3)
                except BaseException:
                    backend.close()
                    raise
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled()
            return self._backend

    def generate_stream(self, prompt, model=None, **kwargs):
        if model is not None and Path(model).resolve() != self.model_path.resolve():
            raise RuntimeError('Modello non supportato dalla release pubblica')
        backend = self._ensure(kwargs.get('cancel_event'))
        return backend.generate_stream(prompt, backend.list_models()[0], **kwargs)

    def generate(self, prompt, model=None):
        return self.generate_stream(prompt, model)

    def close(self):
        with self._lock:
            self._closed = True
            if self._backend is not None:
                try:
                    self._backend.close()
                finally:
                    self._backend = None


def create_interactive_backend(root):
    from src.owned_bonsai_0287 import create_backend
    base = Path(root) / 'models' / 'bonsai'
    return LazyBonsaiBackend(base, factory=lambda: create_backend(root))
