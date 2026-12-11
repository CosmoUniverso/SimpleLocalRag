from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from src.provisioning import load_plan, verify_lock, verify_plan
from src.runtime_manifest import load_manifest, verify_artifacts
from src.settings_loader import load_settings
from src.model_catalog import discover_models
from src.prism_runtime import discover_prism_cli, needs_prism, safe_cli, sha256_file
from src.supply_chain import verify_supply_chain
from src.workspace_lifecycle import CURRENT_WORKSPACE_SCHEMA, load_workspace_state


@dataclass(frozen=True)
class ReadinessCheck:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class ReadinessReport:
    level: str
    ready: bool
    checks: tuple[ReadinessCheck, ...]

    def to_dict(self) -> dict:
        return {
            "level": self.level,
            "ready": self.ready,
            "checks": [asdict(item) for item in self.checks],
        }


def _add(checks: list[ReadinessCheck], name: str, ok: bool, detail: str) -> None:
    checks.append(ReadinessCheck(name=name, ok=bool(ok), detail=str(detail)))


def _find_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _verify_source_manifest(root: Path) -> tuple[bool, str]:
    manifest = root / "SOURCE_MANIFEST.sha256"
    if not manifest.is_file():
        return False, "SOURCE_MANIFEST.sha256 mancante"
    errors = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            errors.append("riga manifest non valida")
            continue
        expected, rel = parts
        rel = rel.strip().lstrip("*")
        path = root / rel
        if not path.is_file():
            errors.append(f"manca {rel}")
            continue
        import hashlib
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest.lower() != expected.lower():
            errors.append(f"hash errato {rel}")
    return (not errors, "manifest sorgenti valido" if not errors else "; ".join(errors[:5]))


def evaluate_readiness(root: str | Path, *, level: str = "core", settings_path: str | Path | None = None) -> ReadinessReport:
    if level not in {"core", "rag", "release"}:
        raise ValueError("level deve essere core, rag o release")
    root = Path(root).resolve()
    checks: list[ReadinessCheck] = []

    version_ok = (3, 10) <= sys.version_info[:2] < (3, 15)
    _add(checks, "python", version_ok, f"Python {sys.version_info.major}.{sys.version_info.minor}")

    if settings_path is None:
        settings_file = root / "settings.json"
    else:
        settings_file = Path(settings_path)
        if not settings_file.is_absolute():
            settings_file = root / settings_file
    settings, warnings = load_settings(settings_file)
    _add(checks, "settings", not warnings, "ok" if not warnings else "; ".join(warnings))

    state = load_workspace_state(root)
    if state is None:
        _add(checks, "workspace", False, "workspace_state.json non inizializzato")
    else:
        ok = state.workspace_schema <= CURRENT_WORKSPACE_SCHEMA
        _add(checks, "workspace", ok, f"schema {state.workspace_schema}/{CURRENT_WORKSPACE_SCHEMA}, app {state.app_version}")

    for module in ("PySide6", "pdfplumber", "docx", "nltk"):
        _add(checks, f"module:{module}", _find_module(module), "disponibile" if _find_module(module) else "mancante")

    if settings.get("database_encryption") == "sqlcipher":
        try:
            from src.sqlite_utils import verify_sqlcipher_available
            version = verify_sqlcipher_available()
            _add(checks, "database-provider", True, f"SQLCipher {version}")
        except Exception as exc:
            _add(checks, "database-provider", False, str(exc))
    else:
        _add(checks, "database-provider", True, "plaintext development profile")

    _add(checks, "execution-mode", True,
         {"auto": "auto (GPU NVIDIA se VRAM sufficiente, fallback CPU)",
          "gpu": "GPU esplicita", "cpu": "CPU/RAM forzata"}.get(
              settings.get("inference_device", "auto"), "auto"))

    if level in {"rag", "release"}:
        if level == "rag":
            generation_models = discover_models(
                root / "models" / "generation",
                settings.get("generation_model_directories", []),
                scan_installed_store=settings.get("scan_installed_model_stores", False),
                scan_common_locations=settings.get("auto_discover_common_models", True),
            )
            # Read the selected model ID without executing or importing a native runtime.
            selected_id = ""
            try:
                selected_id = (root / "selected_model.txt").read_text(encoding="utf-8").strip()
            except OSError:
                pass
            selected = next((m for m in generation_models if m.id == selected_id), None)
            if selected is None and generation_models:
                selected = generation_models[0]
            prism_selected = bool(selected and needs_prism(selected.path))
        else:
            # Client release still needs bundled and manifest-verified artifacts.
            generation_models = sorted((root / "models" / "generation").glob("*.gguf"))
            prism_selected = False

        runtime_dir = root / "runtime"
        manifest_path = runtime_dir / "runtime-manifest.json"
        if prism_selected:
            explicit_prism = settings.get("prism_executable", "")
            prism = (safe_cli(root / Path(explicit_prism)) if explicit_prism else
                     discover_prism_cli() if settings.get("auto_discover_prism", True) else None)
            valid = prism is not None
            detail = "PrismML locale trovato (origine da verificare; test nativo mancante)" if valid else "PrismML CLI non trovato"
            if valid and settings.get("prism_executable"):
                pin = settings.get("prism_sha256", "")
                valid = bool(pin and sha256_file(prism) == pin)
                detail = "PrismML locale con SHA-256 registrato" if valid else "PrismML hash assente o cambiato"
            _add(checks, "runtime-manifest", valid, detail)
        else:
            try:
                manifest = load_manifest(manifest_path)
                runtime_errors = verify_artifacts(runtime_dir, manifest)
                _add(checks, "runtime-manifest", not runtime_errors, "ok" if not runtime_errors else "; ".join(runtime_errors[:5]))
            except Exception as exc:
                _add(checks, "runtime-manifest", False, str(exc))

        _add(checks, "generation-model", bool(generation_models), f"{len(generation_models)} GGUF generativi")

        if settings.get("embedding_backend") == "llamacpp":
            embedding_models = sorted((root / "models" / "embedding").glob("*.gguf"))
            _add(checks, "embedding-model", bool(embedding_models), f"{len(embedding_models)} GGUF embedding")
        else:
            _add(checks, "embedding-model", True, "embedding disattivato")

    if level == "release":
        ok, detail = _verify_source_manifest(root)
        _add(checks, "source-manifest", ok, detail)
        try:
            plan = load_plan(root / "PROVISIONING_PLAN.json")
            plan_checks = verify_plan(root, plan, level="release")
            missing = [f"{c.artifact_id}: {c.detail}" for c in plan_checks if not c.ok]
            _add(checks, "provisioning-plan", not missing, "ok" if not missing else "; ".join(missing[:6]))
        except Exception as exc:
            _add(checks, "provisioning-plan", False, str(exc))

        supply_errors = verify_supply_chain(root, "release")
        _add(checks, "supply-chain", not supply_errors, "ok" if not supply_errors else "; ".join(supply_errors[:5]))

        lock_path = root / "release" / "PROVISIONING_LOCK.json"
        if lock_path.is_file():
            try:
                lock = json.loads(lock_path.read_text(encoding="utf-8"))
                errors = verify_lock(root, lock)
                _add(checks, "provisioning-lock", not errors, "ok" if not errors else "; ".join(errors[:5]))
            except Exception as exc:
                _add(checks, "provisioning-lock", False, str(exc))
        else:
            _add(checks, "provisioning-lock", False, "release/PROVISIONING_LOCK.json mancante")

    ready = all(item.ok for item in checks)
    return ReadinessReport(level=level, ready=ready, checks=tuple(checks))
