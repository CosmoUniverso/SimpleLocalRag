from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

from src.readiness import evaluate_readiness
from src.settings_loader import load_settings
from src.model_catalog import discover_models
from src.prism_runtime import discover_prism_cli
from src.sqlite_utils import database_file_kind
from src.workspace_lifecycle import load_workspace_state


def _app_version(root: Path) -> str:
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"


def _safe_readiness(root: Path, level: str, settings_path: Path | None) -> dict:
    try:
        report = evaluate_readiness(root, level=level, settings_path=settings_path)
        return {
            "ready": report.ready,
            "failed_checks": [item.name for item in report.checks if not item.ok],
            "check_count": len(report.checks),
        }
    except Exception:
        # A diagnostic command should remain usable when the application is broken,
        # but it must not serialize exception text that could contain local paths.
        return {"ready": False, "failed_checks": ["doctor-internal"], "check_count": 0}


def build_doctor_report(root: str | Path, *, settings_path: str | Path | None = None) -> dict:
    """Return a deliberately redacted local diagnostics report.

    The report contains no document names/content, absolute paths, prompt text,
    passphrases, usernames, hostnames, environment variables or model filenames.
    """
    root = Path(root).resolve()
    if settings_path is None:
        settings_file = root / "settings.json"
    else:
        settings_file = Path(settings_path)
        if not settings_file.is_absolute():
            settings_file = root / settings_file

    settings, warnings = load_settings(settings_file)
    state = load_workspace_state(root)
    generation_dir = root / "models" / "generation"
    embedding_dir = root / "models" / "embedding"

    try:
        db_kind = database_file_kind(root / "knowledge.db")
    except Exception:
        db_kind = "unreadable"

    def _count_local_gguf(directory: Path) -> int:
        if not directory.is_dir():
            return 0
        return sum(1 for item in directory.glob("*.gguf") if item.is_file() and not item.is_symlink())

    try:
        catalog = discover_models(
            generation_dir,
            settings.get("generation_model_directories", []),
            scan_installed_store=settings.get("scan_installed_model_stores", False),
            scan_common_locations=settings.get("auto_discover_common_models", True),
        )
        generation_count = len(catalog)
        store_count = sum(item.source == "Archivio locale" for item in catalog)
    except Exception:
        generation_count = 0
        store_count = 0

    try:
        explicit = settings.get("prism_executable", "")
        from src.prism_runtime import safe_cli
        prism_found = (safe_cli(root / explicit) is not None if explicit else
                       discover_prism_cli() is not None if settings.get("auto_discover_prism", True) else False)
    except (OSError, RuntimeError):
        prism_found = False

    report = {
        "schema": 1,
        "app_version": _app_version(root),
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "os_family": platform.system() or "unknown",
        "architecture": platform.machine() or "unknown",
        "settings_warning_count": len(warnings),
        "database": {
            "mode": settings.get("database_encryption", "unknown"),
            "file_kind": db_kind,
        },
        "runtime": {
            "prism_cli_found": prism_found,
            "prism_explicitly_pinned": bool(settings.get("prism_executable") and settings.get("prism_sha256")),
        },
        "presentation": {
            "redaction_enabled": bool(settings.get("redact_sensitive_data", True)),
        },
        "workspace": {
            "initialized": state is not None,
            "schema": state.workspace_schema if state is not None else None,
        },
        "models": {
            "generation_count": generation_count,
            "installed_store_count": store_count,
            "embedding_count": _count_local_gguf(embedding_dir),
            "embedding_enabled": settings.get("embedding_backend") == "llamacpp",
        },
        "readiness": {
            "core": _safe_readiness(root, "core", settings_file),
            "rag": _safe_readiness(root, "rag", settings_file),
        },
    }
    return report


def doctor_json(root: str | Path, *, settings_path: str | Path | None = None) -> str:
    return json.dumps(build_doctor_report(root, settings_path=settings_path), indent=2, sort_keys=True)
