"""Optional selection of multiple local sources within a single trusted root.

Persisted in the existing encrypted application DB, never a separate plaintext
catalog. Default 'all' mode preserves all earlier document libraries.
"""
from pathlib import Path

from src.sqlite_utils import connect_db
from src.workspace_references import linklike

SUPPORTED = frozenset({'.txt', '.pdf', '.docx'})


class SourceSelection:
    def __init__(self, root, db_path, *, workspace=None, external=False):
        self.root = Path(root).resolve()
        self.db_path = db_path
        self.workspace = workspace
        self.external = external
        self.needs_reselection = False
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
            conn.execute('CREATE TABLE IF NOT EXISTS source_selection_active (singleton INTEGER PRIMARY KEY CHECK(singleton=1), root_key TEXT NOT NULL, mode TEXT NOT NULL)')
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def remembered_root(db_path):
        """The active root is stored in the same encrypted DB as its mode.

        Read only, before controller construction. Old DBs have no such table.
        """
        if not Path(db_path).is_file():
            return None
        conn = connect_db(db_path)
        try:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_selection_active'").fetchone():
                return None
            row = conn.execute('SELECT root_key FROM source_selection_active WHERE singleton=1').fetchone()
            return row[0] if row else None
        finally:
            conn.close()

    def set_root(self, root, *, external=False, require_explicit=False):
        self.root = Path(root).resolve()
        self.external = external
        self.needs_reselection = False
        if self.workspace is not None:
            conn = self._connect()
            try:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    _, mode, _, blocked = self._state(conn, ignore_active=True)
                    pending = blocked or (require_explicit and mode == 'all')
                    self._set_active(conn, 'pending' if pending else mode)
                self.needs_reselection = pending
            finally:
                conn.close()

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

    def _keys(self):
        if self.workspace is None:
            return str(self.root), ()
        return self.workspace.key_and_aliases(self.root, external=self.external)

    def _entries_valid(self, entries):
        for rel, kind in entries:
            raw = Path(rel)
            if raw.is_absolute() or raw.anchor or '..' in raw.parts or not raw.parts or ':' in rel:
                return False
            try:
                candidate = self.root
                for part in raw.parts:
                    candidate = candidate / part
                    if linklike(candidate):
                        return False
                candidate = self._authorized(candidate)
                if candidate == self.root or kind not in ('file', 'dir') or (kind == 'dir') != candidate.is_dir():
                    return False
            except (OSError, ValueError, RuntimeError):
                return False
        return True

    def _set_active(self, conn, mode):
        if self.workspace is not None:
            conn.execute('INSERT OR REPLACE INTO source_selection_active VALUES (1,?,?)', (self._keys()[0], mode))

    def _state(self, conn, *, ignore_active=False):
        key, aliases = self._keys()
        keys = tuple(dict.fromkeys((key, *aliases)))
        active = None
        if self.workspace is not None and not ignore_active:
            active = conn.execute('SELECT root_key,mode FROM source_selection_active WHERE singleton=1').fetchone()
            if active is not None and (active[0] != key or active[1] not in ('all', 'selected')):
                return key, 'selected', [], True
        found = []
        for candidate in keys:
            row = conn.execute('SELECT mode FROM source_selection_mode WHERE root=?', (candidate,)).fetchone()
            entries = conn.execute('SELECT relative_path,kind FROM source_selection WHERE root=? ORDER BY relative_path', (candidate,)).fetchall()
            if row is not None or entries:
                found.append((candidate, row[0] if row else None, entries))
        if len(found) == 1:
            stored, mode, entries = found[0]
            # A legacy record at the *new* absolute root alone is not evidence
            # that it belongs to this moved workspace. Only the original alias
            # or explicit stable key can authorize a relocated internal root.
            unexpected_alias = (self.workspace is not None and not self.external
                                and key.startswith('workspace-relative:') and len(aliases) > 1
                                and stored == aliases[-1])
            if active is not None and active[1] != mode:
                return key, 'selected', [], True
            if mode == 'all' and active is None and self.workspace is not None and not ignore_active:
                # Legacy DB has no active-root record; if other roots have
                # selected/pending state we cannot know which was active.
                another_selected = conn.execute("SELECT 1 FROM source_selection_mode WHERE root!=? AND mode!='all' LIMIT 1", (stored,)).fetchone()
                if another_selected:
                    return key, 'selected', [], True
            if not unexpected_alias and (mode == 'all' or (mode == 'selected' and self._entries_valid(entries))):
                return stored, mode, entries, False
        if not found:
            # A missing root is not permission to broaden a historical selection.
            historical = conn.execute("SELECT 1 FROM source_selection_mode WHERE mode!='all' LIMIT 1").fetchone()
            orphan = conn.execute('SELECT 1 FROM source_selection LIMIT 1').fetchone()
            if not historical and not orphan and (active is None or active[1] == 'all'):
                return key, 'all', [], False
        return key, 'selected', [], True

    def get_selection(self):
        conn = self._connect()
        try:
            _, mode, selected, self.needs_reselection = self._state(conn)
            return mode, [(rel, kind) for rel, kind in selected]
        finally:
            conn.close()

    def _write_key(self, conn, *, explicit=False):
        key, _, _, blocked = self._state(conn)
        if blocked:
            if not explicit:
                raise ValueError('Selezionare nuovamente le fonti in modo esplicito')
            # Replace only the ambiguous aliases of this identity, in the same
            # transaction as the explicit new choice. Other roots stay intact.
            key, aliases = self._keys()
            for previous in set((key, *aliases)):
                conn.execute('DELETE FROM source_selection WHERE root=?', (previous,))
                conn.execute('DELETE FROM source_selection_mode WHERE root=?', (previous,))
        return key

    def add(self, path):
        candidate = self._authorized(path)
        if candidate == self.root:
            raise ValueError('La cartella principale è già selezionabile con Tutti i documenti')
        rel = candidate.relative_to(self.root).as_posix()
        kind = 'dir' if candidate.is_dir() else 'file'
        if not self._entries_valid([(rel, kind)]):
            raise ValueError('Fonte non valida')
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                key = self._write_key(conn, explicit=True)
                conn.execute('INSERT OR REPLACE INTO source_selection (root,relative_path,kind) VALUES (?,?,?)', (key, rel, kind))
                conn.execute('INSERT OR REPLACE INTO source_selection_mode (root,mode) VALUES (?,?)', (key, 'selected'))
                self._set_active(conn, 'selected')
            self.needs_reselection = False
        finally:
            conn.close()
        return rel

    def remove(self, relative_path):
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                key = self._write_key(conn)
                conn.execute('DELETE FROM source_selection WHERE root=? AND relative_path=?', (key, str(relative_path)))
                _, mode, _, _ = self._state(conn)
                self._set_active(conn, mode)
        finally:
            conn.close()

    def use_all(self):
        conn = self._connect()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                key = self._write_key(conn, explicit=True)
                conn.execute('INSERT OR REPLACE INTO source_selection_mode (root,mode) VALUES (?,?)', (key, 'all'))
                self._set_active(conn, 'all')
            self.needs_reselection = False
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
