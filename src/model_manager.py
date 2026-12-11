from pathlib import Path

from src.config import MODEL, SETTINGS_MODEL_FILE
from src.inference_backend import InferenceBackend


class ModelManager:
    def __init__(self, backend: InferenceBackend, settings_model_file: str = SETTINGS_MODEL_FILE):
        self.backend = backend
        self.settings_model_file = settings_model_file

    def list_models(self):
        return self.backend.list_models()

    def set_model(self, model_name):
        Path(self.settings_model_file).write_text(model_name, encoding="utf-8")

    def get_model(self):
        selected = ""
        try:
            selected = Path(self.settings_model_file).read_text(encoding="utf-8").strip()
        except OSError:
            pass

        models = self.list_models()
        if selected and selected in models:
            return selected
        if models:
            return models[0]
        # Compatibility fallback for backends that do not expose model discovery.
        return selected or MODEL
