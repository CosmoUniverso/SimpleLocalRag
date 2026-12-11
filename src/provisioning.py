from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path


class ProvisioningError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProvisioningCheck:
    artifact_id: str
    ok: bool
    detail: str


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ProvisioningError(f"Percorso provisioning non consentito: {value}")
    return path


def tree_hash(path: str | Path) -> str:
    root = Path(path).resolve()
    if not root.is_dir():
        raise ProvisioningError(f"Directory non trovata: {root}")
    digest = hashlib.sha256()
    candidates = []
    for candidate in root.rglob("*"):
        if candidate.is_symlink():
            raise ProvisioningError(f"Symlink non consentito nel tree hash: {candidate}")
        if candidate.is_file():
            resolved = candidate.resolve()
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise ProvisioningError(f"File fuori root nel tree hash: {candidate}") from exc
            candidates.append(candidate)
    for candidate in sorted(candidates):
        rel = candidate.relative_to(root).as_posix().encode("utf-8")
        size = candidate.stat().st_size
        file_hash = sha256_file(candidate).encode("ascii")
        digest.update(len(rel).to_bytes(4, "big"))
        digest.update(rel)
        digest.update(size.to_bytes(8, "big"))
        digest.update(file_hash)
    return digest.hexdigest()


def load_plan(path: str | Path) -> dict:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProvisioningError(f"Piano provisioning non valido: {exc}") from exc
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ProvisioningError("Schema provisioning non supportato")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ProvisioningError("Il piano provisioning non contiene artifact")
    seen = set()
    for item in artifacts:
        if not isinstance(item, dict):
            raise ProvisioningError("Artifact provisioning non valido")
        artifact_id = item.get("id")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ProvisioningError("Artifact provisioning senza id")
        if artifact_id in seen:
            raise ProvisioningError(f"Artifact provisioning duplicato: {artifact_id}")
        seen.add(artifact_id)
        if "path" not in item and "glob" not in item:
            raise ProvisioningError(f"Artifact {artifact_id} deve avere path o glob")
        if "path" in item:
            _safe_relative(str(item["path"]))
        if "glob" in item:
            _safe_relative(str(item["glob"]))
        if item.get("kind", "file") not in {"file", "dir", "glob"}:
            raise ProvisioningError(f"kind non valido per {artifact_id}")
    return data


def _matched_paths(root: Path, item: dict) -> list[Path]:
    if "path" in item:
        rel = _safe_relative(str(item["path"]))
        raw_candidate = root / rel
        if raw_candidate.is_symlink():
            raise ProvisioningError(f"Symlink non consentito nel provisioning: {rel.as_posix()}")
        candidate = raw_candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ProvisioningError(f"Artifact fuori root: {item['id']}") from exc
        return [candidate] if candidate.exists() else []
    pattern = _safe_relative(str(item["glob"])).as_posix()
    matches = []
    for candidate in root.rglob("*"):
        if not candidate.exists():
            continue
        rel = candidate.relative_to(root).as_posix()
        if fnmatch.fnmatch(rel, pattern):
            if candidate.is_symlink():
                raise ProvisioningError(f"Symlink non consentito nel provisioning: {rel}")
            resolved = candidate.resolve()
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise ProvisioningError(f"Artifact provisioning fuori root: {rel}") from exc
            matches.append(resolved)
    return sorted(matches)


def verify_plan(root: str | Path, plan: dict, *, level: str = "release") -> list[ProvisioningCheck]:
    root = Path(root).resolve()
    checks: list[ProvisioningCheck] = []
    for item in plan["artifacts"]:
        levels = item.get("required_for", ["release"])
        if level not in levels:
            continue
        matches = _matched_paths(root, item)
        minimum = int(item.get("min_count", 1 if item.get("required", True) else 0))
        kind = item.get("kind", "file")
        valid = []
        for candidate in matches:
            if kind == "file" and candidate.is_file():
                valid.append(candidate)
            elif kind == "dir" and candidate.is_dir():
                valid.append(candidate)
            elif kind == "glob":
                valid.append(candidate)
        ok = len(valid) >= minimum
        detail = f"{len(valid)} artifact trovati; minimo {minimum}"
        checks.append(ProvisioningCheck(item["id"], ok, detail))
    return checks


def create_lock(root: str | Path, plan: dict) -> dict:
    root = Path(root).resolve()
    assets = []
    for item in plan["artifacts"]:
        matches = _matched_paths(root, item)
        for candidate in matches:
            rel = candidate.relative_to(root).as_posix()
            if candidate.is_file():
                assets.append(
                    {
                        "artifact_id": item["id"],
                        "path": rel,
                        "kind": "file",
                        "size": candidate.stat().st_size,
                        "sha256": sha256_file(candidate),
                    }
                )
            elif candidate.is_dir():
                assets.append(
                    {
                        "artifact_id": item["id"],
                        "path": rel,
                        "kind": "dir",
                        "tree_hash": tree_hash(candidate),
                    }
                )
    assets.sort(key=lambda x: (x["artifact_id"], x["path"]))
    return {
        "schema": 1,
        "plan_version": plan.get("version", "unknown"),
        "assets": assets,
    }


def verify_lock(root: str | Path, lock: dict) -> list[str]:
    root = Path(root).resolve()
    if not isinstance(lock, dict) or lock.get("schema") != 1 or not isinstance(lock.get("assets"), list):
        return ["Lock provisioning non valido"]
    errors = []
    seen = set()
    for entry in lock["assets"]:
        try:
            rel = _safe_relative(str(entry["path"]))
            candidate = (root / rel).resolve()
            candidate.relative_to(root)
        except Exception:
            errors.append(f"Path lock non valido: {entry!r}")
            continue
        key = rel.as_posix().lower()
        if key in seen:
            errors.append(f"Asset duplicato nel lock: {rel.as_posix()}")
            continue
        seen.add(key)
        if entry.get("kind") == "file":
            if not candidate.is_file():
                errors.append(f"File provisioning mancante: {rel.as_posix()}")
                continue
            if int(entry.get("size", -1)) != candidate.stat().st_size:
                errors.append(f"Dimensione non valida: {rel.as_posix()}")
            if entry.get("sha256") != sha256_file(candidate):
                errors.append(f"SHA-256 non valido: {rel.as_posix()}")
        elif entry.get("kind") == "dir":
            if not candidate.is_dir():
                errors.append(f"Directory provisioning mancante: {rel.as_posix()}")
                continue
            if entry.get("tree_hash") != tree_hash(candidate):
                errors.append(f"Tree hash non valido: {rel.as_posix()}")
        else:
            errors.append(f"Kind lock non supportato: {rel.as_posix()}")
    return errors


def write_json_atomic(path: str | Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)
