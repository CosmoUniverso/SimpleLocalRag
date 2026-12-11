import hashlib
import heapq
import math
import os
import struct

from src.sqlite_utils import connect_db


def cosine_similarity(a, b):
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def pack_vector(vector):
    values = [float(value) for value in vector]
    if not values or not all(math.isfinite(value) for value in values):
        raise ValueError("Embedding vuoto o contenente NaN/Infinity")
    return memoryview(struct.pack(f"<{len(values)}f", *values)), len(values)


def unpack_vector(blob, dimension):
    dimension = int(dimension)
    expected = 4 * dimension
    raw = bytes(blob)
    if dimension <= 0 or len(raw) != expected:
        raise ValueError("Vector BLOB corrotto o dimensione non valida")
    return struct.unpack(f"<{dimension}f", raw)


class SQLiteVectorStore:
    """Persistent float32 vectors with incremental writes and bounded-memory search."""

    _table = "chunk_embeddings"

    def __init__(self, db_path: str):
        self.db_path = db_path

    def init_db(self):
        conn = connect_db(self.db_path)
        try:
            exists = conn.execute(
                f"SELECT 1 FROM sqlite_master WHERE type='table' AND name='{self._table}'"
            ).fetchone()
            if not exists:
                conn.execute(
                    f"""CREATE TABLE {self._table} (
                        chunk_id INTEGER NOT NULL,
                        backend_id TEXT NOT NULL,
                        text_hash TEXT,
                        vector_blob BLOB NOT NULL,
                        vector_dim INTEGER NOT NULL,
                        PRIMARY KEY (chunk_id, backend_id)
                    )"""
                )
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{self._table}_backend ON {self._table}(backend_id)")
                conn.commit()
                return

            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({self._table})")}
            if "vector_blob" not in columns:
                # dev20/dev21 migration from JSON vectors. Invalid rows are deliberately
                # discarded and will be recomputed from source text on next sync.
                rows = conn.execute(
                    "SELECT chunk_id, backend_id, "
                    + ("text_hash" if "text_hash" in columns else "NULL")
                    + f", vector_json FROM {self._table}"
                ).fetchall()
                conn.execute(
                    f"""CREATE TABLE {self._table}_v2 (
                        chunk_id INTEGER NOT NULL,
                        backend_id TEXT NOT NULL,
                        text_hash TEXT,
                        vector_blob BLOB NOT NULL,
                        vector_dim INTEGER NOT NULL,
                        PRIMARY KEY (chunk_id, backend_id)
                    )"""
                )
                import json
                for chunk_id, backend_id, digest, raw in rows:
                    try:
                        vector = json.loads(raw)
                        blob, dim = pack_vector(vector)
                    except (ValueError, TypeError):
                        continue
                    conn.execute(
                        f"INSERT OR REPLACE INTO {self._table}_v2 VALUES (?,?,?,?,?)",
                        (chunk_id, backend_id, digest, blob, dim),
                    )
                conn.execute(f"DROP TABLE {self._table}")
                conn.execute(f"ALTER TABLE {self._table}_v2 RENAME TO {self._table}")
            else:
                if "text_hash" not in columns:
                    conn.execute(f"ALTER TABLE {self._table} ADD COLUMN text_hash TEXT")
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{self._table}_backend ON {self._table}(backend_id)")
            conn.commit()
        finally:
            conn.close()

    def sync(self, chunks, backend, *, cancel_event=None, progress=None):
        """Atomically update changed vectors using bounded batches.

        Never construct a huge SQL NOT IN (?,...) query (SQLite parameter limit),
        and never embed an entire document library in one Python allocation.
        """
        def check_cancel():
            if cancel_event is not None and cancel_event.is_set():
                from src.streaming_process import GenerationCancelled
                raise GenerationCancelled()
        check_cancel()
        self.init_db()
        backend_id = backend.identity
        ids = {int(c["id"]) for c in chunks}
        conn = connect_db(self.db_path)
        try:
            existing = {
                int(chunk_id): digest
                for chunk_id, digest in conn.execute(
                    f"SELECT chunk_id, text_hash FROM {self._table} WHERE backend_id=?",
                    (backend_id,),
                )
            }
            stale = existing.keys() - ids
            if stale:
                conn.executemany(
                    f"DELETE FROM {self._table} WHERE backend_id=? AND chunk_id=?",
                    ((backend_id, chunk_id) for chunk_id in stale),
                )
            batch = []
            completed = 0
            total = len(chunks)
            if progress is not None:
                progress(0, total)
            def commit_batch():
                nonlocal completed
                check_cancel()
                if not batch:
                    return
                # At most 32 vectors are created in any one call.
                vectors = backend.embed_documents([chunk["text"] for chunk, _ in batch])
                check_cancel()
                if len(vectors) != len(batch):
                    raise ValueError("Embedding backend returned wrong vector count")
                if backend.identity != backend_id:
                    raise RuntimeError("Modello embedding modificato durante la sincronizzazione; operazione annullata")
                rows = []
                dims = set()
                for (chunk, digest), vector in zip(batch, vectors):
                    blob, dim = pack_vector(vector)
                    dims.add(dim)
                    rows.append((int(chunk["id"]), backend_id, digest, blob, dim))
                if len(dims) != 1:
                    raise ValueError("Embedding backend returned inconsistent vector dimensions")
                conn.executemany(
                    f"INSERT OR REPLACE INTO {self._table} "
                    "(chunk_id, backend_id, text_hash, vector_blob, vector_dim) VALUES (?,?,?,?,?)",
                    rows,
                )
                completed += len(batch)
                batch.clear()
                if progress is not None:
                    progress(completed, total)

            for chunk in chunks:
                check_cancel()
                digest = text_sha256(chunk["text"])
                if existing.get(int(chunk["id"])) != digest:
                    batch.append((chunk, digest))
                    if len(batch) == 32:
                        commit_batch()
                else:
                    completed += 1
                    if progress is not None and completed % 128 == 0:
                        progress(completed, total)
            commit_batch()
            if backend.identity != backend_id:
                raise RuntimeError("Modello embedding modificato durante la sincronizzazione")
            if progress is not None:
                progress(total, total)
            check_cancel()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def search(self, query_vector, backend_id: str, limit: int, *, allowed_ids=None):
        """Exact cosine top-k using bounded memory, even for large libraries.

        The previous implementation eagerly materialized every vector as a
        Python tuple in a permanent cache, magnifying RAM consumption.
        """
        limit = int(limit)
        if limit <= 0:
            return []
        q = [float(x) for x in query_vector]
        if not q or not all(math.isfinite(x) for x in q):
            return []
        qnorm = math.sqrt(sum(x * x for x in q))
        if qnorm == 0:
            return []
        permitted = None if allowed_ids is None else {int(cid) for cid in allowed_ids}
        if permitted is not None and not permitted:
            return []
        best = []
        np = None
        if os.environ.get("SLR_NUMPY_EXACT") == "1":
            try:
                import numpy as np
            except ImportError:
                pass
        conn = connect_db(self.db_path)
        try:
            # Focused searches (document cards / entity scope) need not read
            # every BLOB. Bound the number of SQL parameters for old SQLite.
            if (np is not None and os.environ.get("SLR_SCALE_0232_FAST", "1") == "1"
                    and permitted is not None and len(permitted) <= 256):
                ids = sorted(permitted)
                placeholders = ",".join("?" for _ in ids)
                cursor = conn.execute(
                    f"SELECT chunk_id, vector_blob, vector_dim FROM {self._table} "
                    f"WHERE backend_id=? AND chunk_id IN ({placeholders}) ORDER BY chunk_id",
                    (backend_id, *ids))
            else:
                cursor = conn.execute(
                    f"SELECT chunk_id, vector_blob, vector_dim FROM {self._table} "
                    "WHERE backend_id=? ORDER BY chunk_id", (backend_id,)
                )
            while True:
                rows = cursor.fetchmany(128)
                if not rows:
                    break
                eligible = [(int(cid), blob) for cid, blob, dim in rows
                            if (permitted is None or int(cid) in permitted) and int(dim) == len(q)]
                if np is not None and eligible:
                    # Validate each BLOB before joining; never hide corruption.
                    for _, blob in eligible:
                        if len(blob) != 4 * len(q):
                            raise ValueError("Vector BLOB corrotto o dimensione non valida")
                    matrix = np.frombuffer(b''.join(blob for _, blob in eligible), dtype='<f4').reshape(-1, len(q)).astype(np.float64)
                    with np.errstate(invalid='ignore', over='ignore', divide='ignore'):
                        norms = np.sqrt(np.sum(matrix * matrix, axis=1))
                        scores = np.divide(np.sum(matrix * q, axis=1), qnorm * norms,
                                           out=np.zeros(len(eligible)), where=norms > 0)
                    scored = ((cid, float(score)) for (cid, _), score in zip(eligible, scores))
                else:
                    scored = ((cid, cosine_similarity(q, unpack_vector(blob, len(q)))) for cid, blob in eligible)
                for cid, score in scored:
                    if not math.isfinite(score) or score <= 0:
                        continue
                    item = (score, -int(cid))
                    if len(best) < limit:
                        heapq.heappush(best, item)
                    elif item > best[0]:
                        heapq.heapreplace(best, item)
        finally:
            conn.close()
        return [(-neg_cid, score) for score, neg_cid in sorted(best, reverse=True)]


class ContextualVectorStore(SQLiteVectorStore):
    """Independent, versioned derived vectors; never replaces original passage vectors."""
    _table = "context_chunk_embeddings_v1"
