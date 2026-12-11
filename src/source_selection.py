"""Optional selection of multiple local sources within a single trusted root.

Persisted in the existing encrypted application DB, never a separate plaintext
catalog. Default 'all' mode preserves all earlier document libraries.
"""
from pathlib import Path

from src.sqlite_utils import connect_db

SUPPORTED = frozenset({'.txt', '.pdf', '.docx'})


class SourceSelection:
    def __init__(self, root, db_path):
        self.root = Path(root).resolve()
        self.db_path = db_path
        self._init_db()

    def _connect(self):
        return connect_db(self.db_path)

    def _init_db(self):
        conn = self._connect()
        try:
            conn.execute('''CREATE TABLE IF NOT EXISTS source_selection (
                root TEXT NOT NULL, relative_path TEXT NOT NULL, kind TEXT NOT NULL,
                PRIMARY KEY (root, relative_path))''')
            conn.execute('''CREATE TABLE IF NOT EXISTS source_selection_mode (
                root TEXT PRIMARY KEY, mode TEXT NOT NULL)''')
            conn.commit()
        finally:
            conn.close()

    def set_root(self, root):
        self.root = Path(root).resolve()

    def _authorized(self, path):
        candidate = Path(path).expanduser()
        if candidate.is_symlink() or (getattr(candidate, 'is_junction', lambda: False)()):
            raise ValueError('Link e junction non ammessi come fonti')
        candidate = candidate.resolve(strict=True)
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError('La fonte deve trovarsi dentro la cartella biblioteca selezionata')
        if not candidate.is_dir() and not (candidate.is_file() and candidate.suffix.lower() in SUPPORTED):
            raise ValueError('Fonte non supportata: scegliere cartella, PDF, TXT o DOCX')
        return candidate

    def get_selection(self):
        conn = self._connect()
        try:
            row = conn.execute('SELECT mode FROM source_selection_mode WHERE root=?', (str(self.root),)).fetchone()
            mode = row[0] if row is not None else 'all'
            selected = conn.execute('SELECT relative_path,kind FROM source_selection WHERE root=? ORDER BY relative_path',
                                    (str(self.root),)).fetchall()
        finally:
            conn.close()
        return mode, [(rel, kind) for rel, kind in selected]

    def add(self, path):
        candidate = self._authorized(path)
        if candidate == self.root:
            raise ValueError('La cartella principale è già selezionabile con Tutti i documenti')
        rel = candidate.relative_to(self.root).as_posix()
        kind = 'dir' if candidate.is_dir() else 'file'
        conn = self._connect()
        try:
            with conn:
                conn.execute('INSERT OR REPLACE INTO source_selection (root,relative_path,kind) VALUES (?,?,?)',
                             (str(self.root), rel, kind))
                conn.execute('INSERT OR REPLACE INTO source_selection_mode (root,mode) VALUES (?,?)',
                             (str(self.root), 'selected'))
        finally:
            conn.close()
        return rel

    def remove(self, relative_path):
        # Remove by exact opaque selected identifier, never arbitrary filesystem paths.
        conn = self._connect()
        try:
            with conn:
                conn.execute('DELETE FROM source_selection WHERE root=? AND relative_path=?',
                             (str(self.root), str(relative_path)))
        finally:
            conn.close()

    def use_all(self):
        conn = self._connect()
        try:
            with conn:
                conn.execute('INSERT OR REPLACE INTO source_selection_mode (root,mode) VALUES (?,?)',
                             (str(self.root), 'all'))
        finally:
            conn.close()

    def permits(self, file_path):
        path = Path(file_path).resolve()
        if self.root not in path.parents:
            return False
        mode, selected = self.get_selection()  # not for per-file traversal: use predicate_snapshot
        if mode == 'all':
            return True
        return self.predicate_snapshot(mode, selected)(path)

    def scan_entries(self, mode=None, selected=None):
        """Bound traversal to explicitly selected directories/files.

        None means the complete library. Empty tuple means no sources.
        Filesystem type and link checks are repeated by FileWatcher.
        """
        if mode is None or selected is None:
            mode, selected = self.get_selection()
        if mode == 'all':
            return None
        entries = []
        for rel, kind in selected:
            raw = self.root / rel
            if raw.is_symlink() or (getattr(raw, 'is_junction', lambda: False)()):
                continue
            path = raw.resolve()
            if self.root not in path.parents or kind not in ('file', 'dir'):
                continue
            entries.append((path, kind))
        return tuple(entries)

    def predicate_snapshot(self, mode=None, selected=None):
        if mode is None or selected is None:
            mode, selected = self.get_selection()
        root = self.root
        files = set()
        dirs = []
        for rel, kind in selected:
            target = (root / rel).resolve()
            if target != root and root not in target.parents:
                continue
            if kind == 'file':
                files.add(target)
            elif kind == 'dir':
                dirs.append(target)

        def accepted(path):
            candidate = Path(path).resolve()
            if root not in candidate.parents:
                return False
            if mode == 'all':
                return True
            return candidate in files or any(folder in candidate.parents for folder in dirs)
        return accepted
