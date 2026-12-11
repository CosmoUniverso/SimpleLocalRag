from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_REQ_RE = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s#]+)")


class SupplyChainError(RuntimeError):
    pass


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _parse_requirements_file(path: Path, seen: set[Path] | None = None) -> dict[str, str]:
    path = path.resolve()
    seen = set() if seen is None else seen
    if path in seen:
        return {}
    seen.add(path)
    if not path.is_file():
        return {}
    result = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-r ") or line.startswith("--requirement "):
            child = line.split(maxsplit=1)[1]
            result.update(_parse_requirements_file(path.parent / child, seen))
            continue
        match = _REQ_RE.match(line)
        if match:
            result[match.group(1).lower()] = match.group(2)
    return result


def pinned_requirements(root: str | Path) -> list[dict]:
    root = Path(root).resolve()
    merged = {}
    for name in ("requirements.txt", "requirements-build.txt"):
        merged.update(_parse_requirements_file(root / name))
    return [
        {"type": "python-package", "name": name, "version": merged[name]}
        for name in sorted(merged)
    ]


def model_components(root: str | Path) -> list[dict]:
    root = Path(root).resolve()
    components = []
    for family in ("generation", "embedding"):
        folder = root / "models" / family
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.gguf")):
            if path.is_symlink():
                raise SupplyChainError(f"Symlink modello non consentito: {path}")
            resolved = path.resolve()
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise SupplyChainError(f"Modello fuori root: {path}") from exc
            components.append(
                {
                    "type": "gguf-model",
                    "role": family,
                    "path": path.relative_to(root).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": sha256_file(path),
                }
            )
    return components


def runtime_component(root: str | Path) -> dict | None:
    root = Path(root).resolve()
    path = root / "runtime" / "runtime-release.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SupplyChainError(f"runtime-release.json non valido: {exc}") from exc
    return {
        "type": "native-runtime-pin",
        "name": str(data.get("runtime", "unknown")),
        "tag": str(data.get("tag", "")),
        "commit": str(data.get("commit", "")),
        "variant": str(data.get("variant", "")),
        "archive": data.get("archive", {}),
    }


def generate_sbom(root: str | Path) -> dict:
    root = Path(root).resolve()
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    components = pinned_requirements(root)
    runtime = runtime_component(root)
    if runtime:
        components.append(runtime)
    components.extend(model_components(root))
    return {
        "schema": "simplelocalrag-sbom-1",
        "name": "SimpleLocalRag",
        "version": version,
        "components": components,
    }


def _tracked_hash(root: Path, rel: str) -> dict | None:
    path = root / rel
    if not path.is_file():
        return None
    return {"path": rel, "size": path.stat().st_size, "sha256": sha256_file(path)}


def generate_provenance(root: str | Path, sbom_path: str | Path) -> dict:
    root = Path(root).resolve()
    sbom_path = Path(sbom_path).resolve()
    try:
        sbom_path.relative_to(root)
    except ValueError as exc:
        raise SupplyChainError("SBOM fuori root") from exc
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    materials = []
    for rel in (
        "SOURCE_MANIFEST.sha256",
        "PROVISIONING_PLAN.json",
        "runtime/runtime-release.json",
        "settings.example.json",
        "requirements.txt",
        "requirements-build.txt",
    ):
        entry = _tracked_hash(root, rel)
        if entry:
            materials.append(entry)
    materials.extend(
        {
            "path": item["path"],
            "size": item["size"],
            "sha256": item["sha256"],
        }
        for item in model_components(root)
    )
    materials.sort(key=lambda item: item["path"])
    return {
        "schema": "simplelocalrag-provenance-1",
        "name": "SimpleLocalRag",
        "version": version,
        "sbom": {
            "path": sbom_path.relative_to(root).as_posix(),
            "size": sbom_path.stat().st_size,
            "sha256": sha256_file(sbom_path),
        },
        "materials": materials,
        "notes": [
            "Deterministic metadata only; this document is not a cryptographic signature.",
            "Release authenticity requires a separately managed signing key and verification process.",
        ],
    }


def write_json(path: str | Path, payload: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def generate_supply_chain(root: str | Path, output_dir: str | Path = "release") -> tuple[Path, Path]:
    root = Path(root).resolve()
    output = Path(output_dir)
    if not output.is_absolute():
        output = root / output
    output = output.resolve()
    try:
        output.relative_to(root)
    except ValueError as exc:
        raise SupplyChainError("Output supply-chain fuori root") from exc
    output.mkdir(parents=True, exist_ok=True)
    sbom_path = output / "SBOM.json"
    provenance_path = output / "PROVENANCE.json"
    write_json(sbom_path, generate_sbom(root))
    write_json(provenance_path, generate_provenance(root, sbom_path))
    return sbom_path, provenance_path


def verify_supply_chain(root: str | Path, output_dir: str | Path = "release") -> list[str]:
    root = Path(root).resolve()
    output = Path(output_dir)
    if not output.is_absolute():
        output = root / output
    errors = []
    sbom_path = output / "SBOM.json"
    provenance_path = output / "PROVENANCE.json"
    if not sbom_path.is_file():
        errors.append("SBOM.json mancante")
        return errors
    if not provenance_path.is_file():
        errors.append("PROVENANCE.json mancante")
        return errors
    try:
        sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Metadata supply-chain non valido: {exc}"]
    if sbom.get("schema") != "simplelocalrag-sbom-1":
        errors.append("Schema SBOM non valido")
    if provenance.get("schema") != "simplelocalrag-provenance-1":
        errors.append("Schema provenance non valido")
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if sbom.get("version") != version or provenance.get("version") != version:
        errors.append("Versione SBOM/provenance non coerente")
    sbom_ref = provenance.get("sbom", {})
    if sbom_ref.get("sha256") != sha256_file(sbom_path):
        errors.append("Hash SBOM in provenance non valido")
    if int(sbom_ref.get("size", -1)) != sbom_path.stat().st_size:
        errors.append("Dimensione SBOM in provenance non valida")
    for entry in provenance.get("materials", []):
        try:
            rel = Path(str(entry["path"]))
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError
            path = (root / rel).resolve()
            path.relative_to(root)
        except Exception:
            errors.append(f"Materiale provenance con path non valido: {entry!r}")
            continue
        if not path.is_file():
            errors.append(f"Materiale provenance mancante: {rel.as_posix()}")
            continue
        if int(entry.get("size", -1)) != path.stat().st_size:
            errors.append(f"Dimensione provenance non valida: {rel.as_posix()}")
        if entry.get("sha256") != sha256_file(path):
            errors.append(f"SHA-256 provenance non valido: {rel.as_posix()}")
    return errors
