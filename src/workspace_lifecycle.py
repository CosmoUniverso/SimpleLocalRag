from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

WORKSPACE_STATE_FORMAT = 1
CURRENT_WORKSPACE_SCHEMA = 1
DEFAULT_MUTABLE_PATHS = (
    "knowledge.db",
    "settings.json",
    "selected_model.txt",
    "selected_folder.txt",
    "workspace_state.json",
)


class WorkspaceError(RuntimeError):
    pass


class WorkspaceDowngradeError(WorkspaceError):
    pass


class WorkspaceMigrationError(WorkspaceError):
    pass


@dataclass(frozen=True)
class WorkspaceState:
    format: int
    workspace_schema: int
    app_version: str
    updated_at_utc: str
    last_migration_id: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _version_tuple(value: str) -> tuple[int, int, int]:
    match = re.match(r"\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(value))
    if not match:
        return (0, 0, 0)
    return tuple(int(part or 0) for part in match.groups())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _chmod_private(path: Path, *, directory: bool = False) -> None:
    if os.name == "nt":
        return
    try:
        path.chmod(0o700 if directory else 0o600)
    except OSError:
        pass


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _chmod_private(path.parent, directory=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        _chmod_private(path)
    finally:
        try:
            os.unlink(tmp_name)
        except FileNotFoundError:
            pass


def load_workspace_state(root: str | Path) -> WorkspaceState | None:
    path = Path(root) / "workspace_state.json"
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkspaceError(f"workspace_state.json non valido: {exc}") from exc
    if not isinstance(raw, dict):
        raise WorkspaceError("workspace_state.json deve contenere un oggetto JSON")
    try:
        state = WorkspaceState(
            format=int(raw["format"]),
            workspace_schema=int(raw["workspace_schema"]),
            app_version=str(raw["app_version"]),
            updated_at_utc=str(raw["updated_at_utc"]),
            last_migration_id=(None if raw.get("last_migration_id") is None else str(raw["last_migration_id"])),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise WorkspaceError("workspace_state.json incompleto o con tipi non validi") from exc
    if state.format != WORKSPACE_STATE_FORMAT:
        raise WorkspaceError(
            f"Formato workspace non supportato: {state.format}; atteso {WORKSPACE_STATE_FORMAT}"
        )
    return state


def save_workspace_state(root: str | Path, state: WorkspaceState) -> None:
    _write_json_atomic(Path(root) / "workspace_state.json", asdict(state))


def _snapshot_manifest_path(snapshot_dir: Path) -> Path:
    return snapshot_dir / "snapshot.json"


def create_snapshot(
    root: str | Path,
    *,
    migration_id: str,
    from_schema: int,
    to_schema: int,
    app_version: str,
    mutable_paths=DEFAULT_MUTABLE_PATHS,
) -> Path:
    root = Path(root).resolve()
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "-", migration_id).strip(".-") or "migration"
    snapshot_dir = root / "backups" / "migrations" / safe_id
    if snapshot_dir.exists():
        raise WorkspaceMigrationError(f"Snapshot già esistente: {snapshot_dir}")
    snapshot_dir.mkdir(parents=True, exist_ok=False)
    _chmod_private(snapshot_dir, directory=True)

    entries = []
    try:
        for rel in mutable_paths:
            rel_path = Path(rel)
            if rel_path.is_absolute() or ".." in rel_path.parts:
                raise WorkspaceMigrationError(f"Percorso mutabile non consentito: {rel}")
            source = (root / rel_path).resolve()
            try:
                source.relative_to(root)
            except ValueError as exc:
                raise WorkspaceMigrationError(f"Percorso fuori workspace: {rel}") from exc
            entry = {"path": rel_path.as_posix(), "existed": source.is_file()}
            if source.is_file():
                target = snapshot_dir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                _chmod_private(target)
                entry.update(
                    {
                        "sha256": sha256_file(target),
                        "size": target.stat().st_size,
                    }
                )
            entries.append(entry)

        manifest = {
            "format": 1,
            "migration_id": safe_id,
            "created_at_utc": _now(),
            "from_schema": int(from_schema),
            "to_schema": int(to_schema),
            "app_version": str(app_version),
            "files": entries,
        }
        _write_json_atomic(_snapshot_manifest_path(snapshot_dir), manifest)
        return snapshot_dir
    except Exception:
        shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise


def load_snapshot(snapshot_dir: str | Path) -> dict:
    snapshot_dir = Path(snapshot_dir).resolve()
    manifest_path = _snapshot_manifest_path(snapshot_dir)
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkspaceMigrationError(f"Snapshot non valido: {manifest_path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("format") != 1 or not isinstance(raw.get("files"), list):
        raise WorkspaceMigrationError(f"Manifest snapshot non valido: {manifest_path}")
    return raw


def restore_snapshot(root: str | Path, snapshot_dir: str | Path) -> None:
    root = Path(root).resolve()
    snapshot_dir = Path(snapshot_dir).resolve()
    manifest = load_snapshot(snapshot_dir)

    # Validate every entry before mutating the workspace.
    validated = []
    for entry in manifest["files"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise WorkspaceMigrationError("Entry snapshot non valida")
        rel = Path(entry["path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise WorkspaceMigrationError(f"Percorso snapshot non consentito: {rel}")
        destination = (root / rel).resolve()
        try:
            destination.relative_to(root)
        except ValueError as exc:
            raise WorkspaceMigrationError(f"Percorso snapshot fuori workspace: {rel}") from exc
        existed = bool(entry.get("existed"))
        source = snapshot_dir / rel
        if existed:
            if not source.is_file():
                raise WorkspaceMigrationError(f"File snapshot mancante: {rel}")
            expected = str(entry.get("sha256", ""))
            if not expected or sha256_file(source) != expected:
                raise WorkspaceMigrationError(f"Hash snapshot non valido: {rel}")
        validated.append((rel, source, destination, existed))

    for rel, source, destination, existed in validated:
        if existed:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            _chmod_private(destination)
        else:
            try:
                destination.unlink()
            except FileNotFoundError:
                pass


def list_snapshots(root: str | Path) -> list[dict]:
    base = Path(root) / "backups" / "migrations"
    if not base.is_dir():
        return []
    result = []
    for directory in sorted((p for p in base.iterdir() if p.is_dir()), reverse=True):
        try:
            manifest = load_snapshot(directory)
        except WorkspaceMigrationError:
            continue
        manifest = dict(manifest)
        manifest["snapshot_dir"] = str(directory)
        result.append(manifest)
    return result


MigrationFn = Callable[[Path], None]
_MIGRATIONS: dict[int, MigrationFn] = {}


def register_migration(target_schema: int):
    def decorator(func: MigrationFn):
        if target_schema < 1:
            raise ValueError("target_schema deve essere >= 1")
        if target_schema in _MIGRATIONS:
            raise ValueError(f"Migrazione duplicata verso schema {target_schema}")
        _MIGRATIONS[target_schema] = func
        return func
    return decorator


@register_migration(1)
def _migration_1(root: Path) -> None:
    # Schema 1 formalizza lo stato workspace separato dal DB. Le migrazioni del DB
    # restano idempotenti nei rispettivi componenti e vengono eseguite all'avvio.
    (root / "backups" / "migrations").mkdir(parents=True, exist_ok=True)
    _chmod_private(root / "backups", directory=True)
    _chmod_private(root / "backups" / "migrations", directory=True)


def _migration_id(from_schema: int, to_schema: int) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-schema-{from_schema}-to-{to_schema}"


def ensure_workspace(
    root: str | Path,
    *,
    app_version: str,
    target_schema: int = CURRENT_WORKSPACE_SCHEMA,
    allow_downgrade: bool = False,
    database_encryption: str | None = None,
) -> WorkspaceState:
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    state = load_workspace_state(root)
    current_schema = 0 if state is None else state.workspace_schema

    if state is not None and not allow_downgrade and _version_tuple(state.app_version) > _version_tuple(app_version):
        raise WorkspaceDowngradeError(
            f"Downgrade bloccato: workspace creato/aggiornato da {state.app_version}, app corrente {app_version}"
        )
    if current_schema > target_schema:
        raise WorkspaceDowngradeError(
            f"Downgrade schema bloccato: workspace schema {current_schema}, app supporta {target_schema}"
        )

    last_migration_id = state.last_migration_id if state else None
    if current_schema < target_schema and database_encryption == "sqlcipher":
        # Never create a plaintext duplicate of a sensitive legacy index merely to
        # snapshot it. Database migration must happen explicitly first.
        from src.sqlite_utils import database_file_kind
        db_path = root / "knowledge.db"
        if database_file_kind(db_path) == "plaintext":
            raise WorkspaceMigrationError(
                "Migrazione workspace bloccata: knowledge.db è plaintext mentre il profilo richiede SQLCipher. "
                "Migra o ricrea il database cifrato prima di creare snapshot di lifecycle."
            )

    while current_schema < target_schema:
        next_schema = current_schema + 1
        migration = _MIGRATIONS.get(next_schema)
        if migration is None:
            raise WorkspaceMigrationError(f"Migrazione mancante verso workspace schema {next_schema}")
        migration_id = _migration_id(current_schema, next_schema)
        snapshot = create_snapshot(
            root,
            migration_id=migration_id,
            from_schema=current_schema,
            to_schema=next_schema,
            app_version=app_version,
        )
        try:
            migration(root)
            new_state = WorkspaceState(
                format=WORKSPACE_STATE_FORMAT,
                workspace_schema=next_schema,
                app_version=app_version,
                updated_at_utc=_now(),
                last_migration_id=migration_id,
            )
            save_workspace_state(root, new_state)
        except Exception as exc:
            try:
                restore_snapshot(root, snapshot)
            except Exception as rollback_exc:
                raise WorkspaceMigrationError(
                    f"Migrazione {migration_id} fallita e rollback fallito: {rollback_exc}"
                ) from exc
            raise WorkspaceMigrationError(f"Migrazione {migration_id} fallita; rollback eseguito") from exc
        current_schema = next_schema
        state = new_state
        last_migration_id = migration_id

    if state is None:
        state = WorkspaceState(
            format=WORKSPACE_STATE_FORMAT,
            workspace_schema=target_schema,
            app_version=app_version,
            updated_at_utc=_now(),
            last_migration_id=last_migration_id,
        )
        save_workspace_state(root, state)
    elif state.app_version != app_version:
        state = WorkspaceState(
            format=state.format,
            workspace_schema=state.workspace_schema,
            app_version=app_version,
            updated_at_utc=_now(),
            last_migration_id=state.last_migration_id,
        )
        save_workspace_state(root, state)
    return state


def rollback_to_snapshot(root: str | Path, snapshot_id: str) -> WorkspaceState | None:
    root = Path(root).resolve()
    snapshot_dir = root / "backups" / "migrations" / snapshot_id
    if not snapshot_dir.is_dir():
        raise WorkspaceMigrationError(f"Snapshot non trovato: {snapshot_id}")
    restore_snapshot(root, snapshot_dir)
    return load_workspace_state(root)
