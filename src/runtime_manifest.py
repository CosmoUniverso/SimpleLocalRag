import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class ArtifactSpec:
    path: str
    sha256: str
    required: bool = True


def load_manifest(path: str | Path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Manifest runtime non trovato: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data.get("schema") != 1:
        raise ValueError("Schema manifest runtime non supportato")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ValueError("Il manifest runtime deve contenere almeno un artifact")
    seen = set()
    for item in artifacts:
        if not isinstance(item, dict):
            raise ValueError("Artifact runtime non valido")
        artifact_path = item.get("path")
        digest = item.get("sha256")
        required = item.get("required", True)
        if not isinstance(artifact_path, str) or not artifact_path.strip():
            raise ValueError("Path artifact runtime non valido")
        normalized = artifact_path.replace("\\", "/").lower()
        if normalized in seen:
            raise ValueError(f"Artifact duplicato nel manifest: {artifact_path}")
        seen.add(normalized)
        if not isinstance(digest, str) or not _SHA256_RE.fullmatch(digest):
            raise ValueError(f"SHA-256 non valido nel manifest: {artifact_path}")
        if not isinstance(required, bool):
            raise ValueError(f"Campo required non valido: {artifact_path}")
    return data


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_artifacts(root: str | Path, manifest: dict) -> list[str]:
    root = Path(root).resolve()
    errors: list[str] = []
    listed = set()
    for raw in manifest.get("artifacts", []):
        spec = ArtifactSpec(
            path=raw["path"],
            sha256=raw["sha256"].lower(),
            required=raw.get("required", True),
        )
        candidate = (root / spec.path).resolve()
        if root != candidate and root not in candidate.parents:
            errors.append(f"Path fuori dal runtime root: {spec.path}")
            continue
        listed.add(candidate)
        if not candidate.is_file():
            if spec.required:
                errors.append(f"Artifact mancante: {spec.path}")
            continue
        actual = sha256_file(candidate)
        if actual != spec.sha256:
            errors.append(f"SHA-256 non valido: {spec.path} (atteso {spec.sha256}, trovato {actual})")

    if manifest.get("strict", False):
        ignored = {"runtime-manifest.json", "runtime-release.json", ".gitkeep"}
        for candidate in root.rglob("*"):
            if candidate.is_file() and candidate.name not in ignored and candidate.resolve() not in listed:
                errors.append(f"Artifact runtime non elencato in modalità strict: {candidate.relative_to(root)}")
    return errors
