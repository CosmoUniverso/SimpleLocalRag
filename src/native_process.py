"""Bounded native CLI capture, keeping private prompts out of process argv."""
from __future__ import annotations

import subprocess
import tempfile

MAX_OUTPUT_BYTES = 16 * 1024 * 1024


def run_native_bounded(command, *, timeout, env, creationflags=0, max_stdout_bytes=MAX_OUTPUT_BYTES, max_stderr_bytes=4096):
    options = {"creationflags": creationflags} if creationflags else {}
    with tempfile.TemporaryFile(mode="w+b") as out_file, tempfile.TemporaryFile(mode="w+b") as err_file:
        result = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=out_file, stderr=err_file,
            timeout=timeout, env=env, **options,
        )
        out_file.seek(0, 2)
        out_size = out_file.tell()
        if out_size > max_stdout_bytes:
            raise RuntimeError("Output nativo eccessivo: limite di sicurezza raggiunto")
        out_file.seek(0)
        stdout = out_file.read(max_stdout_bytes + 1)
        err_file.seek(0, 2)
        err_size = err_file.tell()
        err_file.seek(max(0, err_size - max_stderr_bytes))
        stderr = err_file.read(max_stderr_bytes)
        # Unit-test subprocess mocks return pre-populated stdout/stderr instead
        # of writing to the passed file handles.
        if not stdout:
            stdout = getattr(result, "stdout", None) or b""
        if not stderr:
            stderr = getattr(result, "stderr", None) or b""
        if len(stdout) > max_stdout_bytes:
            raise RuntimeError("Output nativo eccessivo: limite di sicurezza raggiunto")
        result.stdout = stdout
        result.stderr = stderr[-max_stderr_bytes:]
        return result
