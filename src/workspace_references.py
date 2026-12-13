"""Portable path identities. Resolve references, never rewrite a workspace on move.

The immutable logical origin is recorded once in settings.json. Legacy absolute
internal references then remain meaningful across any number of moves. New path
writes distinguish internal and external references explicitly. No guessed old root.
"""
from pathlib import Path, PurePosixPath
import json
import os
import tempfile

ORIGIN = 'workspace_origin_v1'
INTERNAL = 'workspace-relative:'
EXTERNAL = 'external-absolute:'


class WorkspaceReferenceError(ValueError):
    pass


def relative_to(path, root):
    try:
        return path.relative_to(root)
    except ValueError:
        return None


def linklike(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def atomic_text(path, text):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def read_raw(path):
    path = Path(path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(raw, dict):
        raise WorkspaceReferenceError('Configurazione workspace non valida')
    return raw


class WorkspaceReferences:
    def __init__(self, root, origin=None):
        self.root = Path(root).resolve()
        self.origin = self.root if origin is None else Path(origin)
        self.recorded = origin is not None
        if not self.origin.is_absolute() or '..' in self.origin.parts:
            raise WorkspaceReferenceError('Origine workspace non valida: ripristinare la configurazione originale')

    @classmethod
    def load(cls, root, settings_file=None):
        root = Path(root).resolve()
        raw = read_raw(settings_file or root / 'settings.json')
        origin = raw.get(ORIGIN)
        if ORIGIN in raw and (not isinstance(origin, str) or not origin):
            raise WorkspaceReferenceError('Origine workspace non valida')
        return cls(root, origin)

    def _inside(self, rel):
        # POSIX syntax independent of Windows drive letters. Reject traversal,
        # drive-relative paths, alternate streams and reparse/link components.
        text = str(rel).replace('\\', '/')
        part = PurePosixPath(text)
        if part.is_absolute() or '..' in part.parts or ':' in text or '\x00' in text:
            raise WorkspaceReferenceError('Riferimento interno non valido')
        candidate = self.root
        for component in part.parts:
            candidate = candidate / component
            if linklike(candidate):
                raise WorkspaceReferenceError('Link o junction nel riferimento interno')
        if relative_to(candidate.resolve(), self.root) is None:
            raise WorkspaceReferenceError('Riferimento interno fuori workspace')
        return candidate

    def resolve(self, value):
        if not value:
            return value
        if value.startswith(INTERNAL):
            return str(self._inside(value[len(INTERNAL):]))
        if value.startswith(EXTERNAL):
            path = Path(value[len(EXTERNAL):])
            if not path.is_absolute():
                raise WorkspaceReferenceError('Riferimento esterno non assoluto')
            return str(path)
        path = Path(value)
        if path.is_absolute():
            old = relative_to(path, self.origin)
            current = relative_to(path, self.root)
            # With a recorded origin, legacy absolute paths outside it remain
            # external even if the new workspace now encloses that path.
            rel = old if self.recorded else current
            if rel is not None:
                return str(self._inside(rel.as_posix()))
        return value  # External absolute or existing non-path model identifier.

    def is_external(self, value):
        if value.startswith(EXTERNAL):
            return True
        if value.startswith(INTERNAL):
            return False
        path = Path(value)
        return path.is_absolute() and relative_to(path, self.origin if self.recorded else self.root) is None

    def encode(self, value):
        if not value or value.startswith((INTERNAL, EXTERNAL)):
            return value
        path = Path(value)
        if not path.is_absolute():
            return value
        rel = relative_to(path, self.root)
        if rel is not None:
            self._inside(rel.as_posix())
            return INTERNAL + rel.as_posix()
        return EXTERNAL + str(path)

    def key_and_aliases(self, root, *, external=False):
        """Stable namespaced key; legacy aliases only for provably internal roots."""
        path = Path(root).resolve()
        rel = relative_to(path, self.root)
        if rel is not None and not external:
            key = INTERNAL + rel.as_posix()
            return key, tuple(dict.fromkeys((str(self.origin / rel), str(path))))
        # An external directory at the historical internal location is not an alias.
        key = EXTERNAL + str(path)
        return key, () if relative_to(path, self.origin) is not None else (str(path),)


def ensure_origin(root, settings_file=None):
    """One atomic file replacement, only before first use at a known root.

    A move never mutates this anchor, other config files or DB keys. Failure
    leaves the previous settings bytes intact and aborts initialization.
    """
    root = Path(root).resolve()
    path = Path(settings_file or root / 'settings.json')
    raw = read_raw(path)
    refs = WorkspaceReferences.load(root, path)
    if not refs.recorded:
        raw[ORIGIN] = str(root)
        atomic_text(path, json.dumps(raw, ensure_ascii=False, indent=2, sort_keys=True) + '\n')
        refs = WorkspaceReferences(root, str(root))
    return refs
