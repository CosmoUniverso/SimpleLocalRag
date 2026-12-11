#!/usr/bin/env python3
"""Verify SOURCE_MANIFEST.sha256 without trusting filenames outside project root."""
from __future__ import annotations

import argparse
import hashlib
import re
from pathlib import Path

LINE_RE = re.compile(r"^([0-9a-f]{64})  (.+)$")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".")
    parser.add_argument("--manifest", default="SOURCE_MANIFEST.sha256")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    manifest = (root / args.manifest).resolve()
    if not manifest.is_file():
        print(f"Manifest sorgenti mancante: {manifest}")
        return 2
    errors = []
    seen = set()
    for number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), 1):
        match = LINE_RE.fullmatch(line)
        if not match:
            errors.append(f"Riga {number} non valida")
            continue
        expected, rel_text = match.groups()
        rel = Path(rel_text)
        if rel.is_absolute():
            errors.append(f"Path assoluto vietato: {rel_text}")
            continue
        candidate = (root / rel).resolve()
        if root != candidate and root not in candidate.parents:
            errors.append(f"Path fuori root: {rel_text}")
            continue
        key = str(candidate).lower()
        if key in seen:
            errors.append(f"Path duplicato: {rel_text}")
            continue
        seen.add(key)
        if not candidate.is_file():
            errors.append(f"File mancante: {rel_text}")
            continue
        actual = sha256(candidate)
        if actual != expected:
            errors.append(f"Hash errato: {rel_text}")
    if errors:
        for error in errors:
            print("ERROR:", error)
        return 1
    print(f"SOURCE MANIFEST: PASS - {len(seen)} file verificati")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
