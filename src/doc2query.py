"""0245: bounded deterministic question templates, retrieval hints only.

No generative model, no answer inference. Questions are not evidence. Only
verbatim factual spans supply subjects; the templates add interrogative intent.
"""
from dataclasses import dataclass
from heapq import nsmallest
import re

from src.adaptive_search import numeric_anchors
from src.audit_retrieval import content_terms
from src.bm25 import BM25Index
from src.evidence_packing import _check
from src.fact_entity_index import FactEntityIndex

# Generic linguistic patterns, independent of domain, names and fixture.
_PATTERNS = (
    (re.compile(r'\b(?:ogni|every)\s+\S', re.I),
     ('Con quale frequenza: {s}?', 'Qual è la periodicità di {s}?')),
    (re.compile(r'\b(?:fino alle|fino al|until)\s+\S', re.I),
     ('Qual è il termine di {s}?', 'Qual è la scadenza di {s}?')),
    (re.compile(r'\b(?:dura|durano|lasts)\s+\S', re.I),
     ('Qual è la durata di {s}?', 'Quanto tempo: {s}?')),
)
_FIELD = re.compile(r'^([\w][\w /()\-]{1,70})\s*[:=]\s*\S')
_TRAILING = re.compile(r'\s+(?:avviene|avvengono|è ammessa|è ammesso|si svolge|occurs|takes place)$', re.I)


@dataclass(frozen=True)
class QuestionHint:
    chunk_id: int
    start: int
    end: int
    question: str
    anchor: frozenset
    added: frozenset


def templates(statement):
    """Return subject and bounded templates, never the answer suffix."""
    for pattern, forms in _PATTERNS:
        match = pattern.search(statement)
        if match:
            subject = _TRAILING.sub('', statement[:match.start()].strip()).strip(' ,;:.')
            if 3 <= len(subject) <= 160:
                return subject, tuple(f.format(s=subject) for f in forms)
    field = _FIELD.match(statement)
    if field:
        subject = field[1].strip()
        return subject, (f'Qual è il valore di {subject}?', f'Quale parametro indica {subject}?')
    return '', ()


class DocQueryIndex:
    def __init__(self, chunks, normalize, *, fact_index=None, cancel_event=None, progress=None, extra_hints=(), guarded=False):
        self.normalize = normalize
        self.guarded = guarded
        from src.docquery_guard_0257 import metadata_span
        # Reuse the extractive spans if available; otherwise build a private
        # index (does not activate the fact/entity ranking channel).
        _check(cancel_event)
        facts = fact_index if fact_index is not None else FactEntityIndex(chunks, normalize, cancel_event=cancel_event)
        by_chunk = {}
        for span in facts.facts:
            _check(cancel_event)
            by_chunk.setdefault(span.chunk_id, []).append(span)
        hints = []; tokens = []
        for i, chunk in enumerate(chunks):
            _check(cancel_event)
            original = set(normalize(chunk['text']))
            seen = set()
            for span in by_chunk.get(chunk['id'], ()):
                if guarded and metadata_span(chunk['text'], span.start, span.end):
                    continue
                subject, questions = templates(facts.text(span))
                anchor = frozenset(content_terms(subject, normalize) & original)
                if not anchor:
                    continue
                for question in questions:
                    words = set(normalize(question))
                    added = frozenset(content_terms(question, normalize) - original)
                    if not added or question in seen:
                        continue
                    hints.append(QuestionHint(chunk['id'], span.start, span.end, question, anchor, added))
                    tokens.append(sorted(words)); seen.add(question)
                if len(seen) >= 16:
                    break
            if progress is not None:
                progress(i+1, len(chunks))
        _check(cancel_event)
        seen_keys = {(h.chunk_id, h.question) for h in hints}
        originals = {c['id']: c['text'] for c in chunks} if guarded else {}
        for hint in extra_hints:
            _check(cancel_event)
            if guarded and (hint.chunk_id not in originals or metadata_span(originals[hint.chunk_id], hint.start, hint.end)):
                continue
            key = (hint.chunk_id, hint.question)
            if key not in seen_keys:
                hints.append(hint)
                tokens.append(sorted(set(normalize(hint.question))))
                seen_keys.add(key)
        self.hints = tuple(hints)
        self.index = BM25Index(tokens)
        _check(cancel_event)

    def search(self, query, *, allowed_ids=None, limit=24, cancel_event=None):
        _check(cancel_event)
        if limit <= 0 or numeric_anchors(query) or re.search(r'["«»“”]', query):
            return []
        terms = content_terms(query, self.normalize)
        if len(terms) < 2:
            return []
        best = {}
        for i in self.index.candidate_indices(terms):
            _check(cancel_event)
            h = self.hints[i]
            if allowed_ids is not None and h.chunk_id not in allowed_ids:
                continue
            # A generated intent alone cannot supply identity or evidence.
            if not terms & h.anchor or not terms & h.added:
                continue
            overlap = terms & (h.anchor | h.added)
            if len(overlap)/len(terms) < .4:
                continue
            rank = (-len(overlap), -len(terms & h.anchor), -self.index.score(terms, i))
            if h.chunk_id not in best or rank < best[h.chunk_id]:
                best[h.chunk_id] = rank
        ranked = nsmallest(limit+1, ((*rank, cid) for cid, rank in best.items()))
        if len(ranked) > limit:
            boundary = ranked[limit][:-1]
            ranked = [r for r in ranked[:limit] if r[:-1] < boundary]
        _check(cancel_event)
        return [r[-1] for r in ranked]


class DenseDocQueryIndex:
    """0246: bounded vector index with optional persistent cache; no synthetic text is evidence.

    Embed each distinct question as a passage, share the vector among its
    source IDs, aggregate by maximum similarity (one vote per original chunk).
    Build atomically; never publish partial coverage on cancellation/budget.
    """
    MAX_HINTS = 100_000
    MAX_VECTOR_BYTES = 128 * 1024 * 1024
    BATCH_SIZE = 32
    MIN_SIMILARITY = .65  # experimental, not calibrated for any model
    TIE_MARGIN = .005

    def __init__(self, index, backend, *, cancel_event=None, progress=None, db_path=None):
        import math
        from src.vector_store import pack_vector, unpack_vector
        _check(cancel_event)
        self.identity = backend.identity
        self.normalize = index.normalize
        self.dimension = None
        self.vector_bytes = 0
        groups = {}
        if len(index.hints) > self.MAX_HINTS:
            raise ValueError('Troppe domande potenziali per indice vettoriale volatile')
        for hint in index.hints:
            _check(cancel_event)
            groups.setdefault(hint.question, set()).add(hint.chunk_id)
        self.entries = []
        questions = list(groups)
        cached = {}
        rows = []
        if db_path is not None:
            from src.docquery_cache import read_vectors, write_vectors
            cached = read_vectors(db_path, self.identity, groups, cancel_event, self.MAX_VECTOR_BYTES)
        for start in range(0, len(questions), self.BATCH_SIZE):
            _check(cancel_event)
            batch = questions[start:start+self.BATCH_SIZE]
            missing = [q for q in batch if q not in cached]
            vectors = backend.embed_documents(missing) if missing else []
            _check(cancel_event)
            if backend.identity != self.identity or len(vectors) != len(missing):
                raise ValueError('Modello o numero embedding domande non valido')
            fresh = dict(zip(missing, vectors))
            for question in batch:
                _check(cancel_event)
                if question in cached:
                    blob, dimension = cached[question]
                else:
                    blob, dimension = pack_vector(fresh[question])
                if self.dimension is None:
                    self.dimension = dimension
                if dimension != self.dimension:
                    raise ValueError('Dimensione embedding domande incoerente')
                values = unpack_vector(blob, dimension)
                norm = math.sqrt(sum(v*v for v in values))
                if not norm or not math.isfinite(norm):
                    raise ValueError('Norma embedding domande non valida')
                if question not in cached:
                    blob, _ = pack_vector([v/norm for v in values])
                elif abs(norm - 1.) > .001:
                    raise ValueError("Embedding domande in cache non normalizzato")
                if self.vector_bytes + len(blob) > self.MAX_VECTOR_BYTES:
                    raise ValueError('Budget RAM indice vettoriale domande superato')
                self.vector_bytes += len(blob)
                ids = tuple(sorted(groups[question]))
                self.entries.append((bytes(blob), ids))
                rows.append((question, ids, bytes(blob), dimension))
            if progress is not None:
                progress(min(start+len(batch), len(questions)), len(questions))
        _check(cancel_event)
        if backend.identity != self.identity:
            raise ValueError('Modello embedding domande modificato')
        if db_path is not None:
            write_vectors(db_path, self.identity, rows, cancel_event)
        self.entries = tuple(self.entries)

    def search(self, query, vector, *, allowed_ids=None, limit=24, cancel_event=None):
        import math
        from src.vector_store import pack_vector, unpack_vector
        _check(cancel_event)
        if (limit <= 0 or not self.entries or numeric_anchors(query)
                or re.search(r'["«»“”]', query) or len(content_terms(query, self.normalize)) < 2):
            return []
        blob, dimension = pack_vector(vector)
        if dimension != self.dimension:
            raise ValueError('Dimensione query non compatibile con indice domande')
        values = unpack_vector(blob, dimension)
        norm = math.sqrt(sum(v*v for v in values))
        if not norm or not math.isfinite(norm):
            return []
        unit = tuple(v/norm for v in values)
        best = {}
        for payload, ids in self.entries:
            _check(cancel_event)
            eligible = ids if allowed_ids is None else tuple(cid for cid in ids if cid in allowed_ids)
            if not eligible:
                continue
            score = sum(a*b for a,b in zip(unit, unpack_vector(payload, dimension)))
            if score < self.MIN_SIMILARITY:
                continue
            for cid in eligible:
                _check(cancel_event)
                best[cid] = max(score, best.get(cid, -1.))
        ranked = nsmallest(limit+1, ((-score, cid) for cid, score in best.items()))
        if len(ranked) > limit:
            boundary = ranked[limit][0]
            ranked = [row for row in ranked[:limit] if row[0] < boundary - self.TIE_MARGIN]
        _check(cancel_event)
        return [cid for _, cid in ranked]
