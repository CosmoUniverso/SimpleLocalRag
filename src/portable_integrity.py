from __future__ import annotations

import os
import tempfile
from pathlib import Path

from src.file_manifest import sha256_file, verify_manifest


PORTABLE_MANIFEST_NAME = "PORTABLE_MANIFEST.sha256"
# Files intentionally mutable after distribution. They must never be used as
# trusted executable/runtime inputs and therefore are excluded from the sealed
# portable manifest.
PORTABLE_MUTABLE_PREFIXES = {"pdf_docs", "backups", "models"}

PORTABLE_MUTABLE_NAMES = {
    "settings.json",
    "knowledge.db",
    "selected_model.txt",
    "selected_folder.txt",
    "workspace_state.json",
}


class PortableIntegrityError(RuntimeError):
    pass


def verify_portable_integrity(root: str | Path) -> None:
    """Verify immutable files listed by the portable manifest.

    Runtime verification is strict for application/runtime files. Only explicit
    mutable workspace areas may contain additional files after extraction. Every
    file sealed at build time must still exist and match its SHA-256.
    """
    root = Path(root).resolve()
    manifest = root / PORTABLE_MANIFEST_NAME
    errors = verify_manifest(
        root,
        manifest,
        strict=True,
        exclude_names=PORTABLE_MUTABLE_NAMES,
        allowed_extra_prefixes=PORTABLE_MUTABLE_PREFIXES,
    )
    if errors:
        preview = "; ".join(errors[:5])
        if len(errors) > 5:
            preview += f"; +{len(errors) - 5} altri errori"
        raise PortableIntegrityError(f"Integrità portable non valida: {preview}")


# A successful initial scan is a convenience receipt, not a signature or
# evidence that files have remained unchanged since that scan. The model and
# runtime keep their independent pinned SHA-256 checks before inference.
RECEIPT = Path("backups/diagnostics/portable_checked_0290.txt")
PUBLIC_REQUIRED = (
    "SimpleLocalRAG.exe", "PUBLIC_RELEASE.json", PORTABLE_MANIFEST_NAME,
    "bridge/SLR-Loopback.exe", "bridge/SLR-Provision.exe",
    "models/bonsai/bin/cuda/llama-server.exe",
    "models/bonsai/bin/cpu/llama-server.exe",
    "models/embedding/multilingual-e5-small/config.json",
    "models/embedding/multilingual-e5-small/model.safetensors",
)


def check_public_presence(root: str | Path) -> None:
    root = Path(root).resolve()
    for name in PUBLIC_REQUIRED:
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise PortableIntegrityError(f"File indispensabile mancante/non valido: {name}")


def verify_public_startup(root: str | Path) -> str:
    """Full scan once per manifest; subsequent startups check essential files.

    Return the actual mode for diagnostics. A missing/unwritable receipt is
    safe: the next startup will perform the full scan again. The receipt is
    never distributed and is not an authenticity or tamper-detection guarantee.
    """
    root = Path(root).resolve()
    check_public_presence(root)
    try:
        identity = sha256_file(root / PORTABLE_MANIFEST_NAME)
    except OSError as exc:
        raise PortableIntegrityError("Manifest non leggibile") from exc
    receipt = root / RECEIPT
    try:
        if receipt.read_text(encoding="ascii").strip() == identity:
            return "presence_only"
    except (OSError, UnicodeError):
        pass
    verify_portable_integrity(root)
    temp = None
    try:
        receipt.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=receipt.parent,
                                         prefix=".portable-", delete=False) as handle:
            temp = Path(handle.name)
            handle.write(identity + "\n")
        os.replace(temp, receipt)
    except OSError:
        pass
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
    return "full_initial"
