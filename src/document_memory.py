"""Grounded document-level *extract cards* for hierarchical retrieval.

Cards contain only literal snippets from indexed chunks and the document name;
no LLM summary is fabricated. Vectors use the same offline backend as chunks,
are invalidated by digest, and remain in the selected SQLite database.
"""
from __future__ import annotations

import heapq
import math
import os
from collections import defaultdict
from pathlib import Path

from src.sqlite_utils import connect_db
from src.vector_store import cosine_similarity, pack_vector, unpack_vector, text_sha256


def build_document_cards(chunks: list[dict]):
    grouped = defaultdict(list)
    for chunk in chunks:
        grouped[str(chunk['source_file'])].append(chunk)
    cards = []
    for source, parts in sorted(grouped.items()):
        ordered = sorted(parts, key=lambda c: ((c.get('page_number') or 0),
                                              c.get('chunk_index') or 0, c['id']))
        # Text-only, extractive representation. Keep samples across the file.
        picks = sorted({0, len(ordered)//2, len(ordered)-1})
        snippets = []
        for i in picks:
            excerpt = ' '.join(str(ordered[i]['text']).split())[:240]
            if excerpt and excerpt not in snippets:
                snippets.append(excerpt)
        label = Path(source.replace('\\', '/')).name
        card = f"Documento: {label}. Estratti originali: " + ' ... '.join(snippets)
        cards.append({'source_file': source, 'text': card[:900],
                      'chunk_ids': {int(part['id']) for part in parts}})
    return cards


class DocumentMemoryIndex:
    def __init__(self, db_path):
        self.db_path = db_path

    def sync(self, cards, backend, *, cancel_event=None, progress=None):
        """Transactional hash-based update, 16 embeddings maximum per batch."""
        def check_cancel():
            if cancel_event is not None and cancel_event.is_set():
                from src.streaming_process import GenerationCancelled
                raise GenerationCancelled()
        check_cancel()
        model_id = backend.identity
        conn = connect_db(self.db_path)
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS document_card_embeddings (
                source_file TEXT NOT NULL, backend_id TEXT NOT NULL, text_hash TEXT NOT NULL,
                vector_blob BLOB NOT NULL, vector_dim INTEGER NOT NULL,
                PRIMARY KEY(source_file, backend_id))""")
            existing = dict(conn.execute(
                "SELECT source_file,text_hash FROM document_card_embeddings WHERE backend_id=?",
                (model_id,)))
            targets = {card['source_file']: card for card in cards}
            obsolete = existing.keys() - targets.keys()
            if obsolete:
                conn.executemany(
                    "DELETE FROM document_card_embeddings WHERE source_file=? AND backend_id=?",
                    ((name, model_id) for name in obsolete))
            batch = []
            completed = 0
            total = len(cards)
            if progress is not None:
                progress(0, total)
            def flush():
                nonlocal completed
                check_cancel()
                if not batch:
                    return
                vectors = backend.embed_documents([card['text'] for card, _ in batch])
                check_cancel()
                if len(vectors) != len(batch) or backend.identity != model_id:
                    raise RuntimeError("Embedding documenti incoerente")
                rows = []
                for (card, digest), vector in zip(batch, vectors):
                    blob, dim = pack_vector(vector)
                    rows.append((card['source_file'], model_id, digest, blob, dim))
                conn.executemany("INSERT OR REPLACE INTO document_card_embeddings VALUES (?,?,?,?,?)", rows)
                completed += len(batch)
                batch.clear()
                if progress is not None:
                    progress(completed, total)
            for card in cards:
                check_cancel()
                digest = text_sha256(card['text'])
                if existing.get(card['source_file']) != digest:
                    batch.append((card, digest))
                    if len(batch) == 16:
                        flush()
                else:
                    completed += 1
                    if progress is not None and completed % 128 == 0:
                        progress(completed, total)
            flush()
            if backend.identity != model_id:
                raise RuntimeError("Embedding modificato durante indicizzazione documenti")
            check_cancel()
            conn.commit()
            if progress is not None:
                progress(total, total)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def search(self, vector, backend_id, limit=12):
        if limit <= 0:
            return []
        q = [float(v) for v in vector]
        if not q or not all(math.isfinite(x) for x in q):
            return []
        best = []
        conn = connect_db(self.db_path)
        try:
            rows = conn.execute("SELECT source_file,vector_blob,vector_dim FROM document_card_embeddings WHERE backend_id=?", (backend_id,))
            np = None
            if (os.environ.get("SLR_NUMPY_EXACT") == "1" and
                    os.environ.get("SLR_SCALE_0232_FAST", "1") == "1"):
                try:
                    import numpy as np
                except ImportError:
                    pass
            qnorm = math.sqrt(sum(x * x for x in q))
            while True:
                batch = rows.fetchmany(128)
                if not batch:
                    break
                eligible = [(source, blob) for source, blob, dim in batch if int(dim) == len(q)]
                if np is not None and eligible:
                    for _, blob in eligible:
                        if len(blob) != 4 * len(q):
                            raise ValueError("Vector BLOB corrotto o dimensione non valida")
                    matrix = np.frombuffer(b''.join(blob for _, blob in eligible), dtype='<f4').reshape(-1, len(q)).astype(np.float64)
                    with np.errstate(invalid='ignore', over='ignore', divide='ignore'):
                        norms = np.sqrt(np.sum(matrix * matrix, axis=1))
                        scores = np.divide(np.sum(matrix * q, axis=1), qnorm * norms,
                                           out=np.zeros(len(eligible)), where=(norms > 0) & (qnorm > 0))
                    scored = ((source, float(score)) for (source, _), score in zip(eligible, scores))
                else:
                    scored = ((source, cosine_similarity(q, unpack_vector(blob, len(q)))) for source, blob in eligible)
                for source, score in scored:
                    if not math.isfinite(score) or score <= 0:
                        continue
                    entry = (score, source)
                    if len(best) < limit:
                        heapq.heappush(best, entry)
                    elif entry > best[0]:
                        heapq.heapreplace(best, entry)
        finally:
            conn.close()
        return sorted(best, key=lambda hit: (-hit[0], hit[1]))
