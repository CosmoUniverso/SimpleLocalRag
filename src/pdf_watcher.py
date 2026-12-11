import os
import hashlib
from pathlib import Path

from src.config import DB_PATH
from src.sqlite_utils import connect_db

SUPPORTED_EXTENSIONS = {".pdf", ".txt", ".docx"}

def _is_linklike(path: Path) -> bool:
    if path.is_symlink(): return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())

def stat_fingerprint(path):
    """Persist revision evidence. Hash smaller files to detect metadata-preserving edits.

    Larger documents use stat information for reasonable scan latency: a hostile
    edit preserving *all* timestamps and size is not guaranteed detectable.
    """
    path = Path(path)
    stat = path.stat()
    digest = ""
    if stat.st_size <= 8 * 1024 * 1024:
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        digest = h.hexdigest()
    return (int(stat.st_mtime_ns), int(stat.st_size), int(stat.st_ctime_ns), digest)


class FileWatcher:
    """Persistent local file-state tracker using root-relative database keys."""
    def __init__(self, folder, db_path=DB_PATH, recursive=True, *, structured_chunking=None):
        self.folder = Path(folder).resolve(); self.db_path = db_path; self.recursive = bool(recursive)
        enabled = os.environ.get("SLR_STRUCTURED_CHUNKING") == "1" if structured_chunking is None else bool(structured_chunking)
        self.chunk_policy = "structured_v1" if enabled else "legacy"
        self.path_allowed = None
        self.source_entries = None
        self._init_db(); self._migrate_legacy_absolute_state()
    def _connect(self): return connect_db(self.db_path)
    def _root(self): return self.folder.resolve()
    def _key_for_path(self, file_path):
        path = Path(file_path).resolve(); root = self._root()
        try: return path.relative_to(root).as_posix()
        except ValueError as exc: raise ValueError("Il documento è fuori dalla cartella autorizzata") from exc
    def _path_from_key(self, stored):
        path = Path(stored); root = self._root()
        candidate = path.resolve() if path.is_absolute() else (root / path).resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("Percorso file_state fuori dalla cartella autorizzata")
        return candidate
    def _init_db(self):
        conn=self._connect()
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS file_state (
                source_file TEXT PRIMARY KEY, mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,
                ctime_ns INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'indexed',
                content_sha256 TEXT NOT NULL DEFAULT '',
                chunk_policy TEXT NOT NULL DEFAULT 'legacy')""")
            columns = {r[1] for r in conn.execute("PRAGMA table_info(file_state)")}
            if "ctime_ns" not in columns:
                conn.execute("ALTER TABLE file_state ADD COLUMN ctime_ns INTEGER NOT NULL DEFAULT 0")
            if "status" not in columns:
                conn.execute("ALTER TABLE file_state ADD COLUMN status TEXT NOT NULL DEFAULT 'indexed'")
            if "content_sha256" not in columns:
                conn.execute("ALTER TABLE file_state ADD COLUMN content_sha256 TEXT NOT NULL DEFAULT ''")
            if "chunk_policy" not in columns:
                conn.execute("ALTER TABLE file_state ADD COLUMN chunk_policy TEXT NOT NULL DEFAULT 'legacy'")
            conn.commit()
        finally: conn.close()
    def _migrate_legacy_absolute_state(self):
        conn=self._connect()
        try:
            rows=conn.execute("SELECT source_file,mtime_ns,size,ctime_ns,status,content_sha256,chunk_policy FROM file_state").fetchall()
            with conn:
                for stored,mtime_ns,size,ctime_ns,status,digest,policy in rows:
                    if not Path(stored).is_absolute(): continue
                    try: key=self._key_for_path(stored)
                    except (OSError,ValueError): continue
                    conn.execute("INSERT OR REPLACE INTO file_state(source_file,mtime_ns,size,ctime_ns,status,content_sha256,chunk_policy) VALUES(?,?,?,?,?,?,?)",
                                 (key,int(mtime_ns),int(size),int(ctime_ns),status,digest,policy))
                    conn.execute("DELETE FROM file_state WHERE source_file=?",(stored,))
        finally: conn.close()
    def set_folder(self, folder, clear_state=True):
        self.folder=Path(folder).resolve()
        if clear_state: self.clear_state()
        else: self._migrate_legacy_absolute_state()
    def clear_state(self):
        self._init_db(); conn=self._connect()
        try: conn.execute("DELETE FROM file_state"); conn.commit()
        finally: conn.close()
    def _iter_files(self):
        root = self._root()
        root.mkdir(parents=True, exist_ok=True)
        entries = self.source_entries
        if entries is None:
            entries = ((root, 'dir'),)
        seen = set()
        for entry, kind in entries:
            candidate = Path(entry)
            if _is_linklike(candidate) or not candidate.exists():
                continue
            resolved = candidate.resolve()
            if resolved != root and root not in resolved.parents:
                continue
            if kind == 'file':
                if resolved.is_file() and resolved.suffix.lower() in SUPPORTED_EXTENSIONS:
                    if resolved not in seen and (self.path_allowed is None or self.path_allowed(resolved)):
                        seen.add(resolved)
                        yield resolved
                continue
            if kind != 'dir' or not resolved.is_dir():
                continue
            if not self.recursive:
                iterable = ((resolved, [], [p.name for p in resolved.iterdir() if p.is_file()]),)
            else:
                iterable = os.walk(resolved, followlinks=False)
            for current_root, dirnames, filenames in iterable:
                current = Path(current_root)
                dirnames[:] = [n for n in dirnames if not _is_linklike(current / n)]
                for name in filenames:
                    path = current / name
                    if _is_linklike(path) or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                        continue
                    actual = path.resolve()
                    if root not in actual.parents or actual in seen:
                        continue
                    if self.path_allowed is not None and not self.path_allowed(actual):
                        continue
                    seen.add(actual)
                    yield actual
    def _stored_state(self):
        conn=self._connect()
        try: rows=conn.execute("SELECT source_file,mtime_ns,size,ctime_ns,status,content_sha256,chunk_policy FROM file_state").fetchall()
        finally: conn.close()
        state={}
        for stored,mtime_ns,size,ctime_ns,status,digest,policy in rows:
            try: path=self._path_from_key(stored)
            except ValueError: continue
            state[path]=(int(mtime_ns),int(size),int(ctime_ns),digest,policy)
        return state
    def scan(self, *, cancel_event=None):
        from src.streaming_process import GenerationCancelled
        def check_cancel():
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled()
        check_cancel()
        self._init_db(); current={}
        for file in self._iter_files():
            check_cancel()
            try:
                current[file] = (*stat_fingerprint(file),self.chunk_policy)
            except (OSError, ValueError):
                continue  # A file vanished while scanning; rescan on next update.
        check_cancel()
        stored=self._stored_state(); changes=[]
        for file in sorted(current,key=lambda p:str(p).lower()):
            if file not in stored: changes.append(("new",file))
            elif stored[file]!=current[file]: changes.append(("modified",file))
        for file in sorted(set(stored)-set(current),key=lambda p:str(p).lower()): changes.append(("deleted",file))
        check_cancel()
        return changes
    def mark_processed(self,file_path, *, expected=None, status="indexed", connection=None):
        if status not in {"indexed", "no_text"}:
            raise ValueError("Stato del documento sconosciuto")
        path=Path(file_path).resolve(); key=self._key_for_path(path)
        fingerprint = stat_fingerprint(path)
        if expected is not None and tuple(expected) != fingerprint:
            raise RuntimeError("Documento modificato dopo l'estrazione: indicizzazione da ripetere")
        conn=connection if connection is not None else self._connect()
        try:
            conn.execute("INSERT OR REPLACE INTO file_state(source_file,mtime_ns,size,ctime_ns,status,content_sha256,chunk_policy) VALUES(?,?,?,?,?,?,?)",
                         (key, fingerprint[0],fingerprint[1],fingerprint[2],status,fingerprint[3],self.chunk_policy)); conn.commit()
        finally:
            if connection is None: conn.close()

    def unsearchable_files(self):
        conn=self._connect()
        try:
            rows=conn.execute("SELECT source_file FROM file_state WHERE status='no_text'").fetchall()
            safe = []
            for (stored,) in rows:
                try:
                    safe.append(str(self._path_from_key(stored)))
                except ValueError:
                    continue
            return safe
        finally: conn.close()
    def mark_deleted(self,file_path, *, connection=None):
        key=self._key_for_path(file_path); conn=connection if connection is not None else self._connect()
        try: conn.execute("DELETE FROM file_state WHERE source_file=?",(key,)); conn.commit()
        finally:
            if connection is None: conn.close()
