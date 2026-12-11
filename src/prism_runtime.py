"""Find an existing local PrismML llama.cpp CLI without downloads or drive-wide scans.

PrismML's Bonsai-demo Windows launcher checks bin/cuda, bin/hip,
 bin/vulkan, bin/cpu and local llama.cpp build outputs.  This module only
 looks at those layouts below a small, explicit set of user folders.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

PRISM_FILENAME = "llama-cli.exe" if os.name == "nt" else "llama-cli"
_PRISM_QUANT = re.compile(r"(?:^|[-_.])(ptq1_0|pq2_0)(?=\.gguf$)", re.I)
_BINARY_RELATIVE = (
    "bin/cuda/llama-cli.exe", "bin/vulkan/llama-cli.exe",
    "bin/hip/llama-cli.exe", "bin/cpu/llama-cli.exe",
    "llama.cpp/build/bin/Release/llama-cli.exe",
    "llama.cpp/build/bin/llama-cli.exe",
)
_SEARCH_FOLDERS = ("Downloads", "Download", "Documents", "Documenti", "Desktop")


def needs_prism(model_path: str | Path, *, catalog_label="") -> bool:
    """Detect PTQ1_0/PQ2_0 in filenames, catalog labels or bounded GGUF header.

    Unknown extensionless Ollama blobs stay unknown; no unsupported quantization
    is guessed when metadata doesn't expose an explicit Prism marker.
    """
    if _PRISM_QUANT.search(Path(model_path).name):
        return True
    if re.search(r"(?<![a-z0-9])(?:ptq1_0|pq2_0)(?![a-z0-9])", catalog_label, re.I):
        return True
    path = Path(model_path)
    if path.suffix.lower() == ".gguf" or not path.is_file():
        return False
    try:
        with path.open("rb") as file:
            header = file.read(131072)
        return header[:4] == b"GGUF" and bool(re.search(
            rb"(?<![a-z0-9])(?:ptq1_0|pq2_0)(?![a-z0-9])", header, re.I))
    except OSError:
        return False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_cli(path: Path) -> Path | None:
    """Restrict executable to a real non-symlink local file of the expected name."""
    try:
        path = Path(path).expanduser()
        if path.name.casefold() != "llama-cli.exe" and path.name != "llama-cli":
            return None
        if path.is_symlink() or not path.is_file():
            return None
        # Avoid Windows junctions / symlinked ancestors (not only the executable).
        cursor = path.parent
        while cursor != cursor.parent:
            if cursor.is_symlink() or (hasattr(cursor, "is_junction") and cursor.is_junction()):
                return None
            cursor = cursor.parent
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def discover_prism_cli(*, configured: str = "", home: Path | None = None,
                       env=None) -> Path | None:
    """Known install layouts only; configured path has priority.

    Returns a candidate, not an assertion of official binary provenance.
    The executable can be pinned by SHA-256 through the GUI or CLI.
    """
    variables = os.environ if env is None else env
    direct = [configured, variables.get("PRISM_LLAMA_CLI", "")]
    # A previous Bonsai setup may store either a folder or llama-server.exe
    # in BONSAI_BIN; resolve the sibling CLI without starting any service.
    legacy_bin = str(variables.get("BONSAI_BIN", "")).strip()
    if legacy_bin:
        legacy = Path(legacy_bin)
        direct.append(str((legacy if legacy.is_dir() else legacy.parent) / "llama-cli.exe"))
    for item in direct:
        if item:
            found = safe_cli(Path(item))
            if found:
                return found
    # Portable build layout: engines are application assets, not separately installed apps.
    if home is None:
        packaged = Path(__file__).resolve().parents[1] / "engines" / "prism"
        for relative in ("bin/cuda/llama-cli.exe", "bin/hip/llama-cli.exe",
                         "bin/vulkan/llama-cli.exe", "bin/cpu/llama-cli.exe",
                         "bin/llama-cli.exe", "llama-cli.exe"):
            found = safe_cli(packaged / relative)
            if found:
                return found
    user_home = Path.home() if home is None else Path(home)
    roots = []
    # Recent CosmoAgent/OpenClaw installation contains Prism in runtime_local.
    agent_parent = user_home / "Downloads"
    try:
        agent_folders = [item for item in list(agent_parent.iterdir())[:300]
                         if item.is_dir() and not item.is_symlink()
                         and item.name.casefold().startswith("cosmoagent")]
    except (OSError, RuntimeError):
        agent_folders = []
    for agent in agent_folders:
        try:
            for app in list(agent.iterdir())[:50]:
                if app.is_dir() and not app.is_symlink() and app.name.casefold().startswith("openclaw"):
                    candidate = app / "runtime_local" / "prism" / "bin" / "llama-cli.exe"
                    found = safe_cli(candidate)
                    if found:
                        return found
        except (OSError, RuntimeError):
            continue
    # Historical standalone PrismML install: prioritize new OpenClaw installation
    # above this older location, unless the user explicitly configured BONSAI_BIN.
    if home is None and os.name == "nt":
        found = safe_cli(Path("C:/AI/Bonsai2/runtime/llama-cli.exe"))
        if found:
            return found
    # The earlier standalone Prism installation sometimes lives in Downloads.
    for candidate in (user_home / "Downloads" / "BonsaiRuntime" / "llama-cli.exe",
                      user_home / "Download" / "BonsaiRuntime" / "llama-cli.exe"):
        found = safe_cli(candidate)
        if found:
            return found
    for folder_name in _SEARCH_FOLDERS:
        parent = user_home / folder_name
        try:
            if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()) or not parent.is_dir():
                continue
            roots.extend(parent / name for name in ("Bonsai-demo", "bonsai-demo", "PrismML", "Prism", "Bonsai2"))
            # Only immediate child directories whose *name* identifies the installation.
            # Limit enumeration; no general recursion into Downloads.
            for child in list(parent.iterdir())[:300]:
                if child.name.casefold().startswith(("bonsai-demo", "prismml", "prism-llama", "bonsai2")):
                    roots.append(child)
        except (OSError, RuntimeError):
            continue
    for root in dict.fromkeys(roots):
        try:
            if root.is_symlink() or (hasattr(root, "is_junction") and root.is_junction()) or not root.is_dir():
                continue
        except (OSError, RuntimeError):
            continue
        for rel in _BINARY_RELATIVE:
            found = safe_cli(root / rel)
            if found:
                return found
    return None
