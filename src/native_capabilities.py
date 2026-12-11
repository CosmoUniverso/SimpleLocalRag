"""Opt-in fitting on a verified CLI, not a second GPU scheduler.

Help is a capability advertisement, not proof of actual model/GPU support.
No models, prompts, servers or network are involved in this probe.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from src.native_process import run_native_bounded
from src.offline_env import sanitized_offline_env
from src.prism_runtime import sha256_file


@dataclass(frozen=True)
class NativeCapabilities:
    sha256: str
    version: str = "unknown"
    fit: bool = False
    gpu_auto: bool = False
    reasoning_budget: bool = False
    offline: bool = False
    status: str = "unavailable"
    json_schema: bool = False

    @property
    def supported(self):
        return self.status == "ok" and self.fit and self.gpu_auto and self.offline


def native_env():
    # Native allocation must not be overridden by inherited CLI variables,
    # including remote RPC/model options. Do not mutate the caller's env.
    env = sanitized_offline_env()
    return {k: v for k, v in env.items()
            if not k.upper().startswith("LLAMA_ARG_") or k.upper() == "LLAMA_ARG_OFFLINE"}


def _option(text, flag):
    # Inspect the option declaration, not a mention in arbitrary prose.
    declarations = []
    current = None
    for line in text.splitlines():
        if line.lstrip().startswith("-"):
            if current:
                declarations.append(current)
            current = [line.strip(), line.strip()]
        elif current and line[:1].isspace():
            current[1] += " " + line.strip()
        elif current:
            declarations.append(current)
            current = None
    if current:
        declarations.append(current)
    return [body for head, body in declarations
            if re.search(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])", head)]



def parse_capabilities(digest, version, help_text):
    fit = any(re.search(r"\bon\b", line) and re.search(r"\boff\b", line)
              for line in _option(help_text, "--fit"))
    auto = any(re.search(r"\bdefault\s*:\s*['\"]?auto\b", line, re.I) for line in
               _option(help_text, "--n-gpu-layers") + _option(help_text, "--gpu-layers"))
    # Version output is not copied verbatim; it can include local build paths.
    match = re.search(r"(?:version|build)\s*[:= ]\s*(\d{2,}(?:\s*\([a-fA-F0-9]+\))?)", version, re.I)
    return NativeCapabilities(digest, match.group(1) if match else "unknown", fit, auto,
                              bool(_option(help_text, "--reasoning-budget")),
                              bool(_option(help_text, "--offline")), "ok",
                              bool(_option(help_text, "--json-schema")))


def probe_cli(path, expected_sha256):
    """The caller must first authorize the executable via existing runtime pin."""
    path = Path(path).resolve(strict=True)
    digest = sha256_file(path)
    if not expected_sha256 or digest != expected_sha256.lower():
        raise RuntimeError("Capability probe: runtime senza pin valido")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        outputs = []
        for arg in ("--version", "--help"):
            if sha256_file(path) != digest:
                raise RuntimeError("Capability probe: runtime modificato")
            result = run_native_bounded([str(path), arg], timeout=10, env=native_env(),
                                        creationflags=flags, max_stdout_bytes=1024*1024, max_stderr_bytes=1024*1024)
            if result.returncode:
                return NativeCapabilities(digest, status="probe_failed")
            outputs.append((result.stdout + b"\n" + result.stderr).decode("utf-8", "replace"))
        if sha256_file(path) != digest:
            raise RuntimeError("Capability probe: runtime modificato")
        return parse_capabilities(digest, *outputs)
    except (OSError, subprocess.TimeoutExpired):
        return NativeCapabilities(digest, status="probe_failed")


def fitting_command(command):
    """Leave layer allocation unset; upstream fit cannot adjust fixed -ngl."""
    cmd = list(command)
    i = cmd.index("-ngl")
    if cmd[i+1] != "auto":
        raise ValueError("Native fitting requires automatic allocation")
    cmd[i:i+2] = ["--fit", "on"]
    return cmd
