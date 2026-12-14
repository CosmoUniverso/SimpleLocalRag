from pathlib import Path
from src.workspace_references import INTERNAL, EXTERNAL, WorkspaceReferenceError, atomic_text, relative_to
import hashlib

from src.config import MODEL, SETTINGS_MODEL_FILE
from src.inference_backend import InferenceBackend


class ModelManager:
    def __init__(self, backend: InferenceBackend, settings_model_file: str = SETTINGS_MODEL_FILE, *, workspace=None):
        self.backend = backend
        self.settings_model_file = settings_model_file
        self.workspace = workspace
        self.needs_reselection = False

    def list_models(self):
        return self.backend.list_models()

    def set_model(self, model_name):
        stored = model_name
        if self.workspace is not None:
            if model_name not in self.list_models():
                raise ValueError('Selezionare un modello disponibile')
            entry = getattr(self.backend, '_catalog', {}).get(model_name)
            if entry is not None and (model_name.startswith(('gguf:', 'store:')) or Path(model_name).is_absolute()):
                stored = self.workspace.encode(str(entry.path))
            elif Path(model_name).is_absolute():
                stored = self.workspace.encode(model_name)
        atomic_text(self.settings_model_file, stored)
        self.needs_reselection = False

    def get_model(self):
        selected = ""
        try:
            selected = Path(self.settings_model_file).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            if self.workspace is not None:
                self.needs_reselection = True
                return ''
        models = self.list_models()
        self.needs_reselection = False
        if not selected and self.workspace is not None and Path(self.settings_model_file).exists():
            self.needs_reselection = True
            return ''
        if selected and self.workspace is not None:
            try:
                resolved = self.workspace.resolve(selected)
                candidates = set()
                if resolved in models:
                    candidates.add(resolved)
                # Catalog IDs for registered GGUFs are path hashes; use exact
                # paths, not names or a guessed model. No model is loaded here.
                for identifier, entry in getattr(self.backend, '_catalog', {}).items():
                    if identifier not in models:
                        continue
                    path = Path(entry.path)
                    if Path(resolved).is_absolute() and path == Path(resolved):
                        candidates.add(identifier)
                    rel = relative_to(path, self.workspace.root)
                    if rel is not None and selected.startswith(('gguf:', 'store:')):
                        prefix = selected.split(':', 1)[0]
                        old_id = prefix + ':' + hashlib.sha256(str(self.workspace.origin / rel).encode('utf-8')).hexdigest()[:24]
                        if old_id == selected:
                            candidates.add(identifier)
                if len(candidates) == 1:
                    return candidates.pop()
            except (OSError, ValueError, RuntimeError):
                pass
            self.needs_reselection = True
            return ''
        if selected and selected in models:
            return selected
        if models:
            return models[0]
        # Compatibility fallback for backends that do not expose model discovery.
        return selected or MODEL
