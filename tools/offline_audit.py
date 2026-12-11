#!/usr/bin/env python3
"""Fail-closed static guard against networking/downloads in the Python app layer.

This is intentionally stricter than a linter: production ``src`` may not import common
network clients and may not contain HTTP(S) endpoints or llama.cpp auto-download flags.
It complements (not replaces) OS firewalling and runtime integrity verification.
"""
import argparse
import ast
from pathlib import Path

FORBIDDEN_TOKENS = (
    "-hf", "--hf-repo", "--model-url", "huggingface.co", "hf.co",
    "wget ", "curl ", "invoke-webrequest", "git clone",
)
NETWORK_ROOTS = {
    "socket", "requests", "httpx", "aiohttp", "urllib", "urllib3",
    "http", "ftplib", "telnetlib", "smtplib", "websocket", "websockets",
}


def audit_file(path: Path, display_path: str | None = None):
    errors = []
    text = path.read_text(encoding="utf-8")
    display = display_path or path.as_posix()
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return [f"{display}: sintassi non valida: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            value = node.value.strip().lower()
            if value.startswith(("http://", "https://")):
                errors.append(f"{display}:{node.lineno}: endpoint HTTP(S) non consentito nel core offline")
        imported = []
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported = [node.module]
        for module in imported:
            if path.name == 'offline_guard.py' and module == 'socket':
                continue  # Only here to deny Internet socket operations at runtime.
            if module.split(".", 1)[0] in NETWORK_ROOTS:
                errors.append(f"{display}:{node.lineno}: modulo di rete non consentito: {module}")

    lowered = text.lower()
    for token in FORBIDDEN_TOKENS:
        if token.lower() in lowered:
            errors.append(f"{display}: token di download/remoto non consentito: {token}")
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("root", nargs="?", default="src")
    args = parser.parse_args(argv)
    root = Path(args.root)
    errors = []
    for path in sorted(root.rglob("*.py")):
        try:
            display = path.relative_to(Path.cwd()).as_posix()
        except ValueError:
            display = path.as_posix()
        errors.extend(audit_file(path, display))
    if errors:
        print("OFFLINE AUDIT: FAIL")
        for error in errors:
            print(" -", error)
        return 1
    print("OFFLINE AUDIT: PASS — nessun client/end-point di rete nel core Python")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
