from pathlib import Path
import os

from src.pdf_watcher import stat_fingerprint

import docx
import pdfplumber

from src.chunking import chunk_text, chunk_structured_blocks, chunk_structured_text
from src.config import DB_PATH
from src.sqlite_utils import connect_db


def _docx_heading(paragraph):
    from docx.oxml.ns import qn
    import re
    def outline(element):
        if element is None:
            return None
        props = element.find(qn('w:pPr'))
        level = props.find(qn('w:outlineLvl')) if props is not None else None
        if level is None:
            return None
        val = level.get(qn('w:val'))
        return val is not None and val in set('012345678')
    direct = outline(paragraph._p)
    if direct is not None:
        return direct
    style = paragraph.style
    seen = set()
    while style is not None and style.style_id not in seen:
        seen.add(style.style_id)
        level = outline(style.element)
        if level is not None:
            return level
        if re.fullmatch(r'Heading[1-9]', style.style_id or '', re.I):
            return True
        style = style.base_style
    return False


class DocumentLimitError(ValueError):
    pass


class FileChangedDuringIndexing(RuntimeError):
    """Extraction was performed on a different version from the present file."""


class NoExtractableTextError(ValueError):
    """File could be opened but produced no searchable text; OCR may be needed."""
    def __init__(self, version):
        self.version = version
        super().__init__("Documento privo di testo estraibile: non indicizzato (PDF scansito? OCR necessario)")


class FileIndexer:
    def __init__(self, db_path=DB_PATH, *, root_dir=None, max_file_bytes=256 * 1024 * 1024,
                 max_extracted_chars=20_000_000, max_chunks_per_file=20_000,
                 structured_chunking=None):
        self.db_path = db_path
        self.root_dir = Path(root_dir).resolve() if root_dir else None
        self.max_file_bytes = int(max_file_bytes)
        self.max_extracted_chars = int(max_extracted_chars)
        self.max_chunks_per_file = int(max_chunks_per_file)
        self._schema_ready = False
        self.structured_chunking = (os.environ.get("SLR_STRUCTURED_CHUNKING") == "1"
                                    if structured_chunking is None else bool(structured_chunking))


    def set_root_dir(self, root_dir):
        self.root_dir = Path(root_dir).resolve() if root_dir else None

    def _source_key(self, file_path):
        resolved = Path(file_path).resolve()
        if self.root_dir is None:
            return str(resolved)
        try:
            return resolved.relative_to(self.root_dir).as_posix()
        except ValueError as exc:
            raise ValueError("Il documento è fuori dalla cartella autorizzata") from exc

    def migrate_legacy_absolute_paths(self):
        if self.root_dir is None:
            return 0
        conn = connect_db(self.db_path)
        changed = 0
        try:
            rows = conn.execute("SELECT DISTINCT source_file FROM chunks").fetchall()
            with conn:
                for (stored,) in rows:
                    path = Path(stored)
                    if not path.is_absolute():
                        continue
                    try:
                        rel = path.resolve().relative_to(self.root_dir).as_posix()
                    except (OSError, ValueError):
                        continue
                    self._purge_contextual(conn, stored)
                    conn.execute("UPDATE chunks SET source_file=? WHERE source_file=?", (rel, stored))
                    changed += 1
        finally:
            conn.close()
        return changed

    def _ensure_chunk_index_column(self, cursor):
        cursor.execute("PRAGMA table_info(chunks)")
        columns = {row[1] for row in cursor.fetchall()}
        if "chunk_index" not in columns:
            cursor.execute("ALTER TABLE chunks ADD COLUMN chunk_index INTEGER")

    def clear_db(self, *, include_file_state=False, vacuum=False):
        conn = connect_db(self.db_path)
        try:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_chunk_embeddings_v1'").fetchone():
                conn.execute("DELETE FROM context_chunk_embeddings_v1")
            for table in ("docquery_vectors_v1", "docquery_generated_v1"):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                    conn.execute(f"DELETE FROM {table}")
            conn.execute("DELETE FROM chunks")
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunk_embeddings'"
            ).fetchone():
                conn.execute("DELETE FROM chunk_embeddings")
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_card_embeddings'"
            ).fetchone():
                conn.execute("DELETE FROM document_card_embeddings")
            if include_file_state and conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='file_state'"
            ).fetchone():
                conn.execute("DELETE FROM file_state")
            conn.commit()
            if vacuum:
                conn.execute("VACUUM")
        finally:
            conn.close()

    def init_db(self):
        if self._schema_ready:
            return
        conn = connect_db(self.db_path)
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_file TEXT NOT NULL,
                    page_number INTEGER,
                    chunk_index INTEGER,
                    text TEXT NOT NULL
                )
                """
            )
            self._ensure_chunk_index_column(cursor)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_chunks_source_file ON chunks(source_file)")
            conn.commit()
            self._schema_ready = True
        finally:
            conn.close()

    @staticmethod
    def _purge_contextual(conn, source_key):
        for table in ("docquery_vectors_v1", "docquery_generated_v1"):
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                conn.execute(f"DELETE FROM {table} WHERE chunk_id IN (SELECT id FROM chunks WHERE source_file=?)", (source_key,))
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='context_chunk_embeddings_v1'").fetchone():
            conn.execute("DELETE FROM context_chunk_embeddings_v1 WHERE chunk_id IN "
                         "(SELECT id FROM chunks WHERE source_file=?)", (source_key,))

    def remove_file(self, file_path, *, connection=None):
        source_key = self._source_key(file_path)
        conn = connection if connection is not None else connect_db(self.db_path)
        try:
            self._purge_contextual(conn, source_key)
            conn.execute("DELETE FROM chunks WHERE source_file = ?", (source_key,))
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='document_card_embeddings'").fetchone():
                conn.execute("DELETE FROM document_card_embeddings WHERE source_file = ?", (source_key,))
            conn.commit()
        finally:
            if connection is None:
                conn.close()

    def _check_file(self, file_path):
        size = Path(file_path).stat().st_size
        if size > self.max_file_bytes:
            raise DocumentLimitError(
                f"File troppo grande: {size} byte, limite {self.max_file_bytes} byte"
            )

    def _check_text_budget(self, count):
        if count > self.max_extracted_chars:
            raise DocumentLimitError(
                f"Testo estratto oltre il limite di {self.max_extracted_chars} caratteri"
            )

    def _check_chunk_budget(self, rows):
        if len(rows) > self.max_chunks_per_file:
            raise DocumentLimitError(
                f"Documento oltre il limite di {self.max_chunks_per_file} chunk"
            )

    def _chunk_text(self, text):
        return (chunk_structured_text if self.structured_chunking else chunk_text)(text)

    def _chunks_for_text(self, page_number, text):
        return [(page_number, chunk.chunk_index, chunk.text) for chunk in self._chunk_text(text)]

    def _extract_pdf(self, file_path):
        rows = []
        chars = 0
        global_index = 1
        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                chars += len(text)
                self._check_text_budget(chars)
                for chunk in self._chunk_text(text):
                    rows.append((page_num, global_index, chunk.text))
                    global_index += 1
                self._check_chunk_budget(rows)
        return rows

    def _extract_txt(self, file_path):
        # UTF-8 (including BOM) only: never silently discard undecodable bytes.
        text = Path(file_path).read_text(encoding="utf-8-sig").strip()
        self._check_text_budget(len(text))
        rows = self._chunks_for_text(None, text)
        self._check_chunk_budget(rows)
        return rows

    def _extract_docx(self, file_path):
        doc = docx.Document(file_path)
        blocks = []
        structured = []
        # python-docx >=1.2 preserves the actual XML order of paragraphs and tables.
        # Never append every table after every paragraph: that changes meaning.
        from docx.table import Table
        for item in doc.iter_inner_content():
            if isinstance(item, Table):
                for row in item.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    line = " | ".join(value for value in cells if value)
                    if line:
                        blocks.append(line)
                        structured.append((line, False))
            elif item.text.strip():
                value = item.text.strip()
                blocks.append(value)
                if self.structured_chunking:
                    from src.audit_retrieval import chunk_heading
                    structured.append((value, _docx_heading(item) or bool(chunk_heading(value))))
        text = "\n\n".join(blocks)
        self._check_text_budget(len(text))
        rows = ([(None, c.chunk_index, c.text) for c in chunk_structured_blocks(structured)]
                if self.structured_chunking else self._chunks_for_text(None, text))
        self._check_chunk_budget(rows)
        return rows

    def _extract(self, file_path):
        self._check_file(file_path)
        ext = file_path.suffix.lower()
        if ext == ".pdf":
            return self._extract_pdf(file_path)
        if ext == ".txt":
            return self._extract_txt(file_path)
        if ext == ".docx":
            return self._extract_docx(file_path)
        raise ValueError(f"Formato non supportato: {file_path}")

    def index_file(self, file_path, *, connection=None):
        """Extract first, then replace DB rows in one transaction.

        If extraction fails the previously indexed version is preserved.
        """
        self.init_db()
        file_path = Path(file_path)
        before = stat_fingerprint(file_path)
        rows = self._extract(file_path)
        if stat_fingerprint(file_path) != before:
            raise FileChangedDuringIndexing("Documento modificato durante l'estrazione: ripetere l'indicizzazione")
        if not rows:
            raise NoExtractableTextError(before)
        source_key = self._source_key(file_path)

        conn = connection if connection is not None else connect_db(self.db_path)
        try:
            with conn:
                if stat_fingerprint(file_path) != before:
                    raise FileChangedDuringIndexing("Documento modificato prima del salvataggio: ripetere")
                self._purge_contextual(conn, source_key)
                conn.execute("DELETE FROM chunks WHERE source_file = ?", (source_key,))
                conn.executemany(
                    "INSERT INTO chunks (source_file, page_number, chunk_index, text) VALUES (?, ?, ?, ?)",
                    [(source_key, page, index, text) for page, index, text in rows],
                )
        finally:
            if connection is None:
                conn.close()
        return before
