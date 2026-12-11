"""0244: extractive candidate index, NOT a knowledge graph or truth verifier.

Every span is a verbatim slice of an indexed chunk. Explicit section labels
are a search hint only; no cross-section subject attribution is inferred.
"""
from dataclasses import dataclass
from collections import defaultdict
from heapq import nsmallest
import re

from src.audit_retrieval import content_terms, chunk_heading, heading_lines
from src.adaptive_search import numeric_anchors
from src.bm25 import BM25Index
from src.evidence_packing import EvidenceLinks, _check

# Broad syntax, not corpus-specific facts or aliases. Decimal points are not
# sentence delimiters. A colon field must have a nonempty value.
_SENTENCE = re.compile(r'[^\n]+?(?:[.!?](?=\s|$)|(?=\n|$))')
_FIELD = re.compile(r'^\s*[\w][\w /()\-]{1,70}\s*[:=]\s*\S', re.UNICODE)
_MEASURE = re.compile(r'\b\d+(?:[.,]\d+)?\s*(?:%|[a-zA-Zµ°Ω]{1,15}\b)|\b\d+(?:[.,]\d+)?\s*[:/]\s*\d+|\b(?:ogni|fino alle|fino al|dura|durano|every|until|lasts)\s+\S+', re.I)
# Explicit naming markers, not capitalization-only NER.
_ENTITY = re.compile(r'\b(?:nome(?:\s+del\s+\w+)?|progetto|project|modello|model|sistema|system|servizio|service|dispositivo|device|organizzazione|organization)\s*[:=]\s*([^\n;.!?]{1,100})', re.I)
_GENERIC = 'capitolo sezione appendice chapter section'

@dataclass(frozen=True)
class Span:
    chunk_id: int
    start: int
    end: int
    kind: str


class FactEntityIndex:
    def __init__(self, chunks, normalize, *, links=None, cancel_event=None, progress=None):
        self.parts = {c['id']: c for c in chunks}
        self.normalize = normalize
        self.links = links if links is not None else EvidenceLinks(chunks, cancel_event=cancel_event)
        facts = []; fact_tokens = []; entities = []; entity_tokens = []
        labels = defaultdict(list)
        def add_entity(c, start, end):
            value = c['text'][start:end]
            tokens = [t for t in normalize(value) if t not in generic and not any(x.isdigit() for x in t)]
            if not tokens:
                return
            span = Span(c['id'], start, end, 'label')
            labels[c['id']].append(len(entities))
            entities.append(span); entity_tokens.append(tokens)
        generic = set(normalize(_GENERIC))
        total = len(chunks)
        for i, c in enumerate(chunks):
            _check(cancel_event)
            text = c['text']
            marker = chunk_heading(text)
            if marker and len(heading_lines(text)) == 1:
                start = len(text) - len(text.lstrip())
                add_entity(c, start, start + len(marker))
            for m in _ENTITY.finditer(text):
                _check(cancel_event)
                add_entity(c, *m.span(1))
                if len(labels[c['id']]) >= 16:
                    break
            count = 0
            for m in _SENTENCE.finditer(text):
                _check(cancel_event)
                raw = m.group(); value = raw.strip()
                if len(value) < 8 or len(value) > 400 or value == marker or heading_lines(value):
                    continue
                if _ENTITY.match(value) or not (_FIELD.match(value) or _MEASURE.search(value)):
                    continue
                start = m.start() + len(raw) - len(raw.lstrip())
                tokens = normalize(value)
                if not tokens:
                    continue
                facts.append(Span(c['id'], start, start+len(value), 'statement'))
                fact_tokens.append(tokens); count += 1
                if count >= 32:
                    break
            if progress is not None:
                progress(i+1, total)
        _check(cancel_event)
        self.facts = tuple(facts); self.entities = tuple(entities)
        self.labels = dict(labels)
        self.fact_index = BM25Index(fact_tokens)
        self.entity_index = BM25Index(entity_tokens)
        _check(cancel_event)

    def text(self, span):
        return self.parts[span.chunk_id]['text'][span.start:span.end]

    def search(self, query, *, allowed_ids=None, limit=24, cancel_event=None):
        """Return original chunk IDs, not generated snippets or confidence.

        Scope is applied to both the fact and the associated label. Entity
        matches never suffice on their own. Ties at cutoff are omitted.
        """
        _check(cancel_event)
        if limit <= 0 or numeric_anchors(query) or re.search(r'["«»“”]', query):
            return []
        terms = content_terms(query, self.normalize)
        if len(terms) < 2:
            return []
        valid = lambda cid: allowed_ids is None or cid in allowed_ids
        matched_labels = defaultdict(set)
        for i in self.entity_index.candidate_indices(terms):
            _check(cancel_event)
            cid = self.entities[i].chunk_id
            if valid(cid):
                matched_labels[cid].update(terms & self.entity_index.term_freqs[i].keys())
        best = {}
        for i in self.fact_index.candidate_indices(terms):
            _check(cancel_event)
            cid = self.facts[i].chunk_id
            if not valid(cid):
                continue
            fact = terms & self.fact_index.term_freqs[i].keys()
            label = matched_labels.get(cid, set()) | matched_labels.get(self.links.parents.get(cid), set())
            overlap = fact | label
            if not fact or len(overlap) < 2 or len(overlap)/len(terms) < .4:
                continue
            # Prefer independent label and statement matches, then compact
            # statement coverage. Scores are solely ranking heuristics.
            rank = (-int(bool(label-fact and fact-label)), -len(overlap),
                    -self.fact_index.score(terms, i))
            if cid not in best or rank < best[cid]:
                best[cid] = rank
        # Do not boost unlabelled competitors if a matched explicit label
        # supplies a missing query term. Baseline retrieval is untouched.
        if any(rank[0] == -1 for rank in best.values()):
            best = {cid: rank for cid, rank in best.items() if rank[0] == -1}
        ranked = nsmallest(limit+1, ((*rank, cid) for cid, rank in best.items()))
        if len(ranked) > limit:
            boundary = ranked[limit][:-1]
            ranked = [r for r in ranked[:limit] if r[:-1] < boundary]
        _check(cancel_event)
        return [r[-1] for r in ranked]
