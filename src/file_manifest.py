from __future__ import annotations

import hashlib
from pathlib import Path


class FileManifestError(RuntimeError):
    pass


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def iter_manifest_files(root: str | Path, *, exclude_names=()) -> list[Path]:
    root = Path(root).resolve()
    excluded = {str(name).lower() for name in exclude_names}
    files = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        resolved = path.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise FileManifestError(f"File fuori root: {path}") from exc
        if path.name.lower() in excluded:
            continue
        files.append(path)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix().lower())


def generate_manifest(root: str | Path, output: str | Path, *, exclude_names=()) -> int:
    root = Path(root).resolve()
    output = Path(output)
    if not output.is_absolute():
        output = root / output
    output = output.resolve()
    try:
        output.relative_to(root)
    except ValueError as exc:
        raise FileManifestError("Manifest output fuori root") from exc
    rows = []
    excluded = set(exclude_names) | {output.name}
    for path in iter_manifest_files(root, exclude_names=excluded):
        rel = path.relative_to(root).as_posix()
        rows.append(f"{sha256_file(path)}  {rel}")
    output.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8", newline="\n")
    return len(rows)


def verify_manifest(root: str | Path, manifest: str | Path, *, strict=True, exclude_names=(), allowed_extra_prefixes=()) -> list[str]:
    root = Path(root).resolve()
    manifest = Path(manifest)
    if not manifest.is_absolute():
        manifest = root / manifest
    manifest = manifest.resolve()
    try:
        manifest.relative_to(root)
    except ValueError:
        return ["Manifest fuori root"]
    if not manifest.is_file():
        return [f"Manifest mancante: {manifest}"]
    errors = []
    expected_paths = set()
    for line_no, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            expected, rel_text = line.split("  ", 1)
        except ValueError:
            errors.append(f"Riga manifest non valida: {line_no}")
            continue
        if len(expected) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected):
            errors.append(f"SHA-256 non valido: riga {line_no}")
            continue
        rel = Path(rel_text)
        if rel.is_absolute() or ".." in rel.parts:
            errors.append(f"Path manifest non consentito: {rel_text}")
            continue
        raw_candidate = root / rel
        if raw_candidate.is_symlink():
            errors.append(f"Symlink non consentito nel manifest: {rel_text}")
            continue
        candidate = raw_candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            errors.append(f"Path manifest fuori root: {rel_text}")
            continue
        key = rel.as_posix().lower()
        if key in expected_paths:
            errors.append(f"Path duplicato nel manifest: {rel_text}")
            continue
        expected_paths.add(key)
        if not candidate.is_file() or candidate.is_symlink():
            errors.append(f"File manifest mancante/non valido: {rel_text}")
            continue
        actual = sha256_file(candidate)
        if actual.lower() != expected.lower():
            errors.append(f"SHA-256 non valido: {rel_text}")

    if strict:
        actual_paths = {
            path.relative_to(root).as_posix().lower()
            for path in iter_manifest_files(root, exclude_names=set(exclude_names) | {manifest.name})
        }
        allowed_prefixes = tuple(
            str(prefix).strip("/\\").lower() + "/"
            for prefix in allowed_extra_prefixes
            if str(prefix).strip("/\\")
        )
        for rel in sorted(actual_paths - expected_paths):
            if allowed_prefixes and rel.startswith(allowed_prefixes):
                continue
            errors.append(f"File non elencato nel manifest strict: {rel}")
        for rel in sorted(expected_paths - actual_paths):
            if not any(rel in error.lower() for error in errors):
                errors.append(f"File atteso non presente: {rel}")
    return errors
