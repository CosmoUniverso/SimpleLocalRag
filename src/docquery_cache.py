"""Private derived caches, stored through the existing database security layer."""
from src.sqlite_utils import connect_db
from src.vector_store import text_sha256, unpack_vector
import math
from src.evidence_packing import _check

VECTOR_TABLE = 'docquery_vectors_v1'
QUESTION_TABLE = 'docquery_generated_v1'


def init(conn):
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {VECTOR_TABLE} (
        chunk_id INTEGER NOT NULL, backend_id TEXT NOT NULL, question_hash TEXT NOT NULL,
        vector_blob BLOB NOT NULL, vector_dim INTEGER NOT NULL,
        PRIMARY KEY(chunk_id,backend_id,question_hash))''')
    conn.execute(f'CREATE INDEX IF NOT EXISTS idx_docquery_vectors_backend ON {VECTOR_TABLE}(backend_id,question_hash)')
    conn.execute(f'''CREATE TABLE IF NOT EXISTS {QUESTION_TABLE} (
        chunk_id INTEGER NOT NULL, generator_id TEXT NOT NULL, text_hash TEXT NOT NULL,
        questions_json TEXT NOT NULL, PRIMARY KEY(chunk_id,generator_id))''')
    conn.commit()


def read_vectors(path, identity, groups, cancel_event=None, max_bytes=128*1024*1024):
    conn = connect_db(path)
    try:
        init(conn)
        wanted = {text_sha256(q): q for q in groups}
        result = {}
        size = 0
        for digest, blob, dim in conn.execute(f'SELECT question_hash,vector_blob,vector_dim FROM {VECTOR_TABLE} WHERE backend_id=? AND length(vector_blob)<=?', (identity,max_bytes)):
            _check(cancel_event)
            if digest not in wanted or wanted[digest] in result:
                continue
            try:
                norm = math.sqrt(sum(v*v for v in unpack_vector(blob,dim)))
                if not math.isfinite(norm) or abs(norm-1.) > .001:
                    continue
            except (TypeError, ValueError, OverflowError):
                continue
            size += len(blob)
            if size > max_bytes:
                raise ValueError('Budget cache vettoriale domande superato')
            result[wanted[digest]] = (bytes(blob), dim)
        return result
    finally:
        conn.close()


def write_vectors(path, identity, rows, cancel_event=None):
    conn = connect_db(path)
    try:
        init(conn)
        existing = set(conn.execute(f'SELECT chunk_id,question_hash FROM {VECTOR_TABLE} WHERE backend_id=?', (identity,)))
        for question, ids, blob, dim in rows:
            _check(cancel_event)
            digest = text_sha256(question)
            for cid in ids:
                _check(cancel_event)
                existing.discard((cid,digest))
                conn.execute(f'''INSERT INTO {VECTOR_TABLE} VALUES (?,?,?,?,?)
                    ON CONFLICT(chunk_id,backend_id,question_hash) DO UPDATE SET
                    vector_blob=excluded.vector_blob, vector_dim=excluded.vector_dim
                    WHERE vector_blob!=excluded.vector_blob OR vector_dim!=excluded.vector_dim''',
                    (cid,identity,digest,blob,dim))
        for cid,digest in existing:
            _check(cancel_event)
            conn.execute(f'DELETE FROM {VECTOR_TABLE} WHERE chunk_id=? AND backend_id=? AND question_hash=?', (cid,identity,digest))
        _check(cancel_event)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
