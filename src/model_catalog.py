"""Offline GGUF discovery. Read-only local directories and optional local model manifests.

Nothing here starts a daemon, performs network I/O, downloads models, or copies blobs.
All discovered paths are revalidated before being used by the inference backend.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

_DIGEST = re.compile(r"^sha256:([a-fA-F0-9]{64})$")
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024
_MAX_MODELS = 1500
_MAX_VISITS = 12000
_MAX_DEPTH = 10


@dataclass(frozen=True)
class ModelEntry:
    id: str
    label: str
    path: Path
    root: Path
    source: str
    requires_gguf_magic: bool = False

    def public_info(self):
        # Deliberately omit absolute paths: the model selector must not disclose
        # usernames, mount points or customer directory layouts on screen.
        return {"id": self.id, "label": self.label, "source": self.source}


def _under(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _safe_file(path: Path, root: Path, *, allow_extensionless=False) -> Path | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        resolved = path.resolve(strict=True)
        base = root.resolve(strict=True)
        if not _under(resolved, base):
            return None
        if not allow_extensionless and path.suffix.casefold() != ".gguf":
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _id(prefix: str, path: Path) -> str:
    return prefix + ":" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:24]


def scan_gguf_roots(primary: Path, extra_roots: Iterable[Path]) -> list[ModelEntry]:
    """Bounded recursion; no symlink traversal, including NTFS symlink/junctions."""
    output: list[ModelEntry] = []
    seen_paths: set[Path] = set()
    visited = 0
    roots = [(Path(primary), True)] + [(Path(p), False) for p in extra_roots]
    for root, is_primary in roots:
        try:
            if root.is_symlink() or not root.is_dir():
                continue
            base = root.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        stack = [(base, 0)]
        while stack and visited < _MAX_VISITS and len(output) < _MAX_MODELS:
            folder, depth = stack.pop()
            try:
                items = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
            except (OSError, RuntimeError):
                continue
            next_dirs = []
            for path in items:
                visited += 1
                if visited > _MAX_VISITS or len(output) >= _MAX_MODELS:
                    break
                try:
                    if path.is_symlink():
                        continue
                    resolved = path.resolve(strict=True)
                    if not _under(resolved, base):
                        continue
                    if path.is_dir():
                        # Do not traverse Windows junction/reparse-point directories.
                        if depth < _MAX_DEPTH and not (os.name == "nt" and hasattr(path, "is_junction") and path.is_junction()):
                            next_dirs.append(resolved)
                        continue
                except (OSError, RuntimeError):
                    continue
                checked = _safe_file(path, base)
                if checked is None or checked in seen_paths:
                    continue
                seen_paths.add(checked)
                rel = checked.relative_to(base).as_posix()
                if is_primary:
                    identifier = rel
                    label = f"{rel}  [Progetto]"
                    source = "Progetto"
                else:
                    identifier = _id("gguf", checked)
                    label = f"{checked.name}  [Cartella esterna]"
                    source = "Cartella esterna"
                output.append(ModelEntry(identifier, label, checked, base, source))
            stack.extend((p, depth + 1) for p in reversed(next_dirs))
    return output


def installed_store_roots() -> list[Path]:
    """Read local Ollama-like manifest layout, without requiring its application.

    Environment override is only a model *directory*, never a server URL.
    """
    override = os.environ.get("OLLAMA_MODELS", "").strip()
    roots = [Path(override).expanduser()] if override else []
    roots.append(Path.home() / ".ollama" / "models")
    # Windows default location is also under USERPROFILE, handled by Path.home().
    return list(dict.fromkeys(roots))


def scan_local_model_manifests(roots: Iterable[Path]) -> list[ModelEntry]:
    """Resolve content-addressed GGUF blobs via *local* model manifest JSON.

    Does not trust manifests as arbitrary file paths. Only a verified digest
    maps to blobs/sha256-HEX within the same store. One registry layer only.
    """
    output: list[ModelEntry] = []
    seen: set[Path] = set()
    for store in roots:
        store = Path(store)
        try:
            if store.is_symlink() or not store.is_dir():
                continue
            store = store.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        manifests = store / "manifests"
        blobs = store / "blobs"
        if not manifests.is_dir() or not blobs.is_dir() or manifests.is_symlink() or blobs.is_symlink():
            continue
        manifest_files = scan_files_bounded(manifests)
        for manifest in manifest_files:
            if len(output) >= _MAX_MODELS:
                return output
            try:
                if manifest.stat().st_size > _MAX_MANIFEST_BYTES:
                    continue
                metadata = json.loads(manifest.read_text(encoding="utf-8"))
                layers = metadata.get("layers", [])
                if not isinstance(layers, list):
                    continue
                for layer in layers[:32]:
                    if not isinstance(layer, dict) or layer.get("mediaType") != "application/vnd.ollama.image.model":
                        continue
                    digest = layer.get("digest", "")
                    match = _DIGEST.fullmatch(digest) if isinstance(digest, str) else None
                    if not match:
                        continue
                    blob = blobs / ("sha256-" + match.group(1).lower())
                    checked = _safe_file(blob, blobs, allow_extensionless=True)
                    if checked is None or checked in seen:
                        continue
                    with checked.open("rb") as handle:
                        if handle.read(4) != b"GGUF":
                            continue
                    seen.add(checked)
                    # Same directory structure as the manifest registry name.
                    rel = manifest.relative_to(manifests)
                    label_name = "/".join(rel.parts[-3:]) if len(rel.parts) >= 3 else rel.as_posix()
                    output.append(ModelEntry(
                        _id("store", checked), f"{label_name}  [Archivio locale]",
                        checked, blobs.resolve(strict=True), "Archivio locale",
                        requires_gguf_magic=True,
                    ))
                    break
            except (OSError, RuntimeError, ValueError, UnicodeError, json.JSONDecodeError, TypeError):
                continue
    return output


def scan_files_bounded(base: Path) -> list[Path]:
    try:
        base = base.resolve(strict=True)
    except (OSError, RuntimeError):
        return []
    result: list[Path] = []
    stack = [(base, 0)]
    visited = 0
    while stack and visited < _MAX_VISITS and len(result) < _MAX_MODELS:
        folder, depth = stack.pop()
        try:
            items = sorted(folder.iterdir(), key=lambda x: x.name.casefold())
        except (OSError, RuntimeError):
            continue
        pending = []
        for item in items:
            visited += 1
            if visited > _MAX_VISITS:
                break
            try:
                if item.is_symlink():
                    continue
                real = item.resolve(strict=True)
                if not _under(real, base):
                    continue
                if item.is_dir():
                    if depth < _MAX_DEPTH and not (os.name == "nt" and hasattr(item, "is_junction") and item.is_junction()):
                        pending.append(real)
                elif item.is_file():
                    result.append(real)
            except (OSError, RuntimeError):
                continue
        stack.extend((p, depth+1) for p in reversed(pending))
    return result


def common_gguf_locations(home: Path | None = None) -> tuple[list[Path], list[tuple[Path, Path]]]:
    """Bounded, local-only discovery of GGUF in familiar user folders.

    Examine files directly in Downloads/Desktop/Documents and selectively recurse
    into clearly named model folders (e.g. Downloads/Bonsai2). Never enumerate a
    whole drive or recurse through an arbitrary Downloads tree. Does not hydrate
    cloud-backed OneDrive locations or follow Windows junctions / symlinks.
    """
    base = Path(home) if home is not None else Path.home()
    dirs: list[Path] = []
    direct: list[tuple[Path, Path]] = []
    # Windows may localize display labels, but these underlying directory names
    # remain standard in the common English/Italian user profiles.
    for label in ("Downloads", "Download", "Desktop", "Documents", "Documenti"):
        folder = base / label
        try:
            if (folder.is_symlink() or
                (hasattr(folder, "is_junction") and folder.is_junction()) or
                not folder.is_dir()):
                continue
            real_base = folder.resolve(strict=True)
            # Bound inspection of immediate children. No general filesystem search.
            for item in sorted(folder.iterdir(), key=lambda q: q.name.casefold())[:500]:
                try:
                    if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
                        continue
                    if item.is_dir():
                        norm = re.sub(r"[ _-]+", "", item.name.casefold())
                        if ("bonsai" in norm or norm in {
                            "gguf", "ggufs", "models", "modelli", "localmodels",
                            "llms", "llama", "llamacpp", "aimodels",
                        } or norm.startswith(("qwen", "mistral", "gemma"))):
                            dirs.append(item)
                    elif item.suffix.casefold() == ".gguf":
                        checked = _safe_file(item, real_base)
                        if checked is not None:
                            direct.append((checked, real_base))
                except (OSError, RuntimeError):
                    continue
        except (OSError, RuntimeError):
            continue
    # Stable deduplication in the original discovery order.
    return list(dict.fromkeys(dirs)), list(dict.fromkeys(direct))


def _embedding_only(name: str) -> bool:
    """Filter well-known embedding/reranker-only model families from chat menu."""
    normalized = name.casefold()
    return bool(re.search(
        r"(?:^|[/\\_.-])(?:mxbai-embed|nomic-embed|qwen3-embedding|"
        r"multilingual-e5|snowflake-arctic-embed|bge-reranker|"
        r"bge-(?:small|base|large|m3)|gte-(?:small|base|large)|reranker)"
        r"(?:[/\\_.-]|$)", normalized,
    ))


def discover_models(primary: Path, extra_roots: Iterable[Path] = (), *,
                    scan_installed_store: bool = False,
                    scan_common_locations: bool = True,
                    direct_gguf_files: Iterable[Path] = ()) -> list[ModelEntry]:
    common_dirs, common_files = common_gguf_locations() if scan_common_locations else ([], [])
    entries = scan_gguf_roots(primary, [*extra_roots, *common_dirs])
    auto_roots = {item.resolve() for item in common_dirs}
    entries = [
        ModelEntry(e.id, e.label.replace("[Cartella esterna]", "[Rilevamento automatico]"),
                   e.path, e.root, "Rilevamento automatico", e.requires_gguf_magic)
        if e.source == "Cartella esterna" and e.root in auto_roots else e
        for e in entries
    ]
    existing = {entry.path for entry in entries}
    for model_path, root in common_files:
        if model_path not in existing and len(entries) < _MAX_MODELS:
            existing.add(model_path)
            entries.append(ModelEntry(
                _id("gguf", model_path), f"{model_path.name}  [Rilevamento automatico]",
                model_path, root, "Rilevamento automatico",
            ))
    # Explicit single-file imports require no model service, registry or copying.
    # Always revalidate the path; stale/moved files simply disappear.
    for selected in direct_gguf_files:
        try:
            source = Path(selected).expanduser()
            if source.is_symlink() or (hasattr(source.parent, "is_junction") and source.parent.is_junction()):
                continue
            resolved = _safe_file(source, source.parent)
            if resolved is None or resolved in existing:
                continue
            with resolved.open("rb") as stream:
                if stream.read(4) != b"GGUF":
                    continue
            existing.add(resolved)
            entries.append(ModelEntry(_id("gguf", resolved), f"{resolved.name}  [File scelto]",
                                      resolved, resolved.parent, "File scelto", True))
        except (OSError, RuntimeError):
            continue
    if scan_installed_store:
        stored = scan_local_model_manifests([*installed_store_roots(), *extra_roots])
        used_paths = {e.path for e in entries}
        entries.extend(e for e in stored if e.path not in used_paths)
    # Keep legacy project models first; exclude embedding-only models from generation.
    return [entry for entry in entries if not _embedding_only(entry.label)]
