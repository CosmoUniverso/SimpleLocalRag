import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def private_text_file(text: str, *, prefix: str = "slr-", suffix: str = ".txt"):
    """Create a short-lived local text file without putting sensitive text in argv.

    ``mkstemp`` creates the file with restrictive permissions on POSIX. Cleanup uses a
    best-effort overwrite before unlinking; this reduces casual recovery but cannot
    guarantee physical erasure on SSD/copy-on-write filesystems.
    """
    fd, raw_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, text=True)
    path = Path(raw_path)
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        fd = -1
        yield path
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            size = path.stat().st_size
            with path.open("r+b", buffering=0) as handle:
                remaining = size
                block = b"\x00" * min(65536, max(1, size))
                while remaining > 0:
                    chunk = block[: min(len(block), remaining)]
                    handle.write(chunk)
                    remaining -= len(chunk)
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
