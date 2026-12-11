"""Cancellable local CLI streaming, no HTTP and no prompt in argv or log files.

The main caller does not block on stdout.read(): cancellation also works while
models are loading or the native process has not emitted a byte yet.
"""
from __future__ import annotations

import codecs
import os
import queue
import subprocess
import tempfile
import threading
from time import monotonic


class GenerationCancelled(Exception):
    """User explicitly stopped the running local process."""


class GenerationTimedOut(RuntimeError):
    pass


class GenerationProcessError(RuntimeError):
    def __init__(self, returncode, stderr_tail=""):
        self.returncode = int(returncode)
        # Keep sensitive native logs internal; outer layers must not print tail.
        self.stderr_tail = stderr_tail
        from src.runtime_failure import classify_native_error
        self.category, hint = classify_native_error(stderr_tail)
        super().__init__(f"Il runtime locale ha restituito codice {self.returncode} ({self.category}). {hint}")


def _stop_process(proc):
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)


def stream_local_process(argv, *, env, timeout, on_delta, cancel_event, cwd=None,
                         max_stdout_bytes=16 * 1024 * 1024):
    """Return final text; stdout chunks streamed via callback on caller's worker thread.

    stderr goes to an unlinked OS temporary file rather than PIPE, preventing
    native diagnostics from deadlocking when stderr buffers fill. Native stderr
    is only used internally by the GPU retry classifier.
    """
    if cancel_event.is_set():
        raise GenerationCancelled()
    opts = {}
    if os.name == "nt":
        opts["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    started = monotonic()
    chunks = []
    incoming = queue.Queue(maxsize=256)
    reader_stop = threading.Event()
    # Prevent runaway native output from exhausting RAM if a fork loops.
    if not isinstance(max_stdout_bytes, int) or max_stdout_bytes < 1024:
        raise ValueError("Limite output nativo non valido")
    received_bytes = 0
    with tempfile.TemporaryFile(mode="w+b") as stderr_file:
        proc = subprocess.Popen(
            list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=stderr_file, env=env, cwd=cwd, bufsize=0, **opts,
        )
        reader = None
        try:
            def pump():
                try:
                    while True:
                        chunk = proc.stdout.read(2048)
                        if not chunk:
                            break
                        while not reader_stop.is_set():
                            try:
                                incoming.put(chunk, timeout=0.1)
                                break
                            except queue.Full:
                                continue
                except (OSError, ValueError):
                    pass
                finally:
                    while not reader_stop.is_set():
                        try:
                            incoming.put(None, timeout=0.1)
                            break
                        except queue.Full:
                            continue

            reader = threading.Thread(target=pump, name="SLR-stdout", daemon=True)
            reader.start()
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            finished = False
            while not finished:
                if cancel_event.is_set():
                    raise GenerationCancelled()
                if monotonic() - started > timeout:
                    raise GenerationTimedOut("Tempo massimo di generazione raggiunto")
                try:
                    data = incoming.get(timeout=0.05)
                except queue.Empty:
                    continue
                if data is None:
                    finished = True
                    break
                received_bytes += len(data)
                if received_bytes > max_stdout_bytes:
                    raise RuntimeError("Output nativo eccessivo: generazione interrotta per sicurezza")
                fragment = decoder.decode(data)
                if fragment:
                    chunks.append(fragment)
                    on_delta(fragment)
            remaining = decoder.decode(b"", final=True)
            if remaining:
                chunks.append(remaining)
                on_delta(remaining)
            if cancel_event.is_set():
                raise GenerationCancelled()
            # EOF does not imply the native process has exited.
            while True:
                if cancel_event.is_set():
                    raise GenerationCancelled()
                remaining_time = timeout - (monotonic() - started)
                if remaining_time <= 0:
                    raise GenerationTimedOut("Tempo massimo di generazione raggiunto")
                try:
                    code = proc.wait(timeout=min(0.05, remaining_time))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if cancel_event.is_set():
                raise GenerationCancelled()
            if code != 0:
                stderr_file.seek(0, 2)
                size = stderr_file.tell()
                stderr_file.seek(max(0, size - 4096))
                tail = stderr_file.read().decode("utf-8", "replace")
                raise GenerationProcessError(code, tail)
            return "".join(chunks).strip()
        finally:
            reader_stop.set()
            _stop_process(proc)
            if proc.stdout:
                proc.stdout.close()
            if reader:
                reader.join(timeout=1)
