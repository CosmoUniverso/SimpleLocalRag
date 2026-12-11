"""Experimental corpus-grounded retrieval helpers; no network or persistent cache."""
from __future__ import annotations
import re
from dataclasses import dataclass
from collections import defaultdict
from src.adaptive_search import numeric_anchors, respects_numeric_anchors
from src.semantic_discovery import extract_meaning
from src.bm25 import BM25Index
from src.vector_store import cosine_similarity
from src.streaming_process import GenerationCancelled
import math

# Interrogatives and request boilerplate are not evidence of an answer.
_FILL = 'chi cosa quale quali quanto quanti quanta dove quando come perché perche dimmi trova cerca cerco ricordo ricordare sapere informazione informazioni documento documenti progetto progetti riferimento precedente parlami raccontami descrivimi spiegami mostrami indicami'.split()

@dataclass(frozen=True)
class EvidenceAssessment:
    coverage: float
    anchors_met: bool
    lexical_support: bool
    topical_only: bool
    reason: str


def content_terms(query,normalize):
    # Separate a trailing request to identify/cite the sources from the
    # factual request. Never drop the first clause or a new factual question.
    clauses=re.split(r'[;?]',query)
    factual=[]
    for clause in clauses:
        if factual and re.search(r'\b(?:font[ei]|document[oi]|sched[ae]|citazion[ei])\b',clause,re.I) and re.search(r'\b(?:apparteng\w*|usare|cit\w*|proveng\w*)\b',clause,re.I) and not re.search(r'\b(?:contien\w*|descriv\w*|riport\w*|indica\w*)\b',clause,re.I):
            continue
        if clause.strip(): factual.append(clause)
    meaning=extract_meaning(' '.join(factual) or query)
    return set(normalize(meaning)) - set(normalize(' '.join(_FILL)))


def assess(query, hits, normalize, term_lookup=None, *, terms=None):
    terms = content_terms(query,normalize) if terms is None else terms
    eligible = [h for h in hits if respects_numeric_anchors(query, h['text'])]
    matches = [terms & (term_lookup(h) if term_lookup else set(normalize(h['text']))) for h in eligible]
    coverage = max((len(m) / max(1, len(terms)) for m in matches), default=0.)
    supported = bool(terms and any(len(m) >= min(2,len(terms)) and len(m)/len(terms) >= .6 for m in matches))
    anchors_met = bool(eligible) if numeric_anchors(query) else True
    return EvidenceAssessment(coverage, anchors_met, supported, bool(eligible) and not supported,
                              'lexical_candidate' if supported else 'missing_anchors' if not anchors_met else 'insufficient_lexical_support')


# Deliberately conservative: only structurally marked headings at the start
# of a chunk. Page breaks alone do not imply a new chapter.
_HEADING = re.compile(r"^(?:#{1,6}\s+[^\n]{1,120}|(?:capitolo|sezione|appendice|chapter|section)\s+(?:[0-9]+(?:\.[0-9]+)*|[IVXLCDM]+|[A-Z])(?:[ .:–-]+[^\n]{1,100})?)$", re.I)


def heading_lines(text):
    return [line.strip() for line in text.splitlines() if _HEADING.fullmatch(line.strip())]


def chunk_heading(text):
    line = text.lstrip().split('\n',1)[0].strip()
    return line if _HEADING.fullmatch(line) else None


def build_sections(chunks, *, window=4, include_text=True, heading_aware=False):
    """Cover every passage in contiguous page/section windows; no fabricated text."""
    groups = defaultdict(list)
    for c in chunks:
        groups[str(c['source_file'])].append(c)
    cards = []
    for source, items in sorted(groups.items()):
        ordered = sorted(items, key=lambda c: (c.get('page_number') or 0,c.get('chunk_index') or 0,c['id']))
        parts=[]; heading=None
        def emit():
            if not parts: return
            card={'source_file':source,'chunk_ids':tuple(c['id'] for c in parts)}
            if heading_aware: card['heading']=heading
            if include_text: card['text']='\n'.join(c['text'] for c in parts)
            cards.append(card)
        for chunk in ordered:
            marker=chunk_heading(chunk['text']) if heading_aware else None
            if parts and (len(parts)>=window or (marker and marker!=heading)):
                emit(); parts=[]
            if marker: heading=marker
            parts.append(chunk)
        emit()
    return cards


class SectionIndex:
    def __init__(self,chunks,normalize,normalized_by_id=None,*,heading_aware=False):
        self.heading_aware=heading_aware
        self.cards=build_sections(chunks,include_text=normalized_by_id is None,heading_aware=heading_aware)
        self._normalized_by_id = normalized_by_id if heading_aware else None
        if normalized_by_id is None:
            self.index=BM25Index([normalize(c.pop('text')) for c in self.cards])
        else:
            self.index=BM25Index([[term for cid in c['chunk_ids'] for term in normalized_by_id[cid]] for c in self.cards])
        self.normalize=normalize
        self._semantic_cache=None
    def search(self,query,chunk_by_id,allowed=None,limit=48):
        words=self.normalize(query)
        termset=set(words)
        ranked=[]
        for idx in self.index.candidate_indices(words):
            card=self.cards[idx]
            if allowed is not None and not (all(cid in allowed for cid in card['chunk_ids']) if self.heading_aware else any(cid in allowed for cid in card['chunk_ids'])): continue
            ranked.append((self.index.score(words,idx),idx))
        ranked.sort(key=lambda x:(-x[0],x[1]))
        result=[]
        for _,idx in ranked[:12]:
            ids=[cid for cid in self.cards[idx]['chunk_ids'] if allowed is None or cid in allowed]
            def terms(cid):
                return set(self._normalized_by_id[cid]) if self._normalized_by_id is not None else set(self.normalize(chunk_by_id[cid]['text']))
            matches=[(len(termset & terms(cid)),cid) for cid in ids]
            result.extend(cid for count,cid in sorted(matches,key=lambda x:(-x[0],x[1])) if count)
        return list(dict.fromkeys(result))[:limit]

    def prepare_semantic(self, backend, chunk_by_id, *, cancel_event=None, progress=None, expected_dim=None):
        """Prepare the existing bounded volatile cache, publishing only a complete build."""
        if not self.cards or len(self.cards)>2048:
            return False
        identity=backend.identity
        def check():
            if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
            if backend.identity!=identity: raise ValueError('Section model changed')
        check()
        total=len(self.cards)
        if self._semantic_cache is not None and self._semantic_cache[0]==identity:
            if expected_dim is not None and len(self._semantic_cache[1][0])!=expected_dim:
                self._semantic_cache=None
                raise ValueError('Invalid section vectors')
            if progress is not None: progress(total,total)
            check()
            return True
        self._semantic_cache=None
        vectors=[]
        dim=expected_dim
        if progress is not None: progress(0,total)
        for start in range(0,total,16):
            check()
            batch=self.cards[start:start+16]
            texts=['\n'.join(' '.join(chunk_by_id[cid]['text'].split())[:220] for cid in card['chunk_ids']) for card in batch]
            result=backend.embed_documents(texts)
            check()
            if len(result)!=len(batch): raise ValueError('Invalid section embeddings')
            for v in result:
                if dim is None: dim=len(v)
                if not dim or len(v)!=dim or not all(math.isfinite(x) for x in v): raise ValueError('Invalid section vectors')
            vectors.extend(result)
            if progress is not None: progress(len(vectors),total)
        check()
        self._semantic_cache=(identity,vectors)
        return True

    def semantic_search(self, query_vector, backend, chunk_by_id, allowed=None, cancel_event=None):
        if not self.cards or len(self.cards)>2048: return []
        if self.heading_aware and allowed is not None and not any(set(c['chunk_ids'])<=allowed for c in self.cards): return []
        identity=backend.identity
        if not self.prepare_semantic(backend, chunk_by_id, cancel_event=cancel_event, expected_dim=len(query_vector)):
            return []
        ranked=[]
        for card,v in zip(self.cards,self._semantic_cache[1]):
            if len(v)!=len(query_vector): continue
            if self.heading_aware and allowed is not None and not set(card['chunk_ids'])<=allowed: continue
            ids=[cid for cid in card['chunk_ids'] if allowed is None or cid in allowed]
            if not ids: continue
            score=cosine_similarity(query_vector,v)
            if math.isfinite(score) and score>0: ranked.append((score,ids))
        if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
        if backend.identity!=identity: raise ValueError('Section model changed')
        ranked.sort(key=lambda item:-item[0])
        # A non-discriminative card ranking is not useful evidence.
        if len(ranked)>1 and ranked[0][0]-ranked[min(11,len(ranked)-1)][0]<.005: return []
        return list(dict.fromkeys(cid for _,ids in ranked[:12] for cid in ids))


def retry_query(query, normalize, hits):
    """Only remove boilerplate, retain all numbers and literal quoted strings."""
    if numeric_anchors(query) or re.search(r'["«»“”]',query): return None
    terms=set(normalize(query)); fillers=set(normalize(' '.join(_FILL)))
    words=re.findall(r'[\wÀ-ÿ]+',query)
    reduced=' '.join(w for w in words if set(normalize(w)) & (terms-fillers))
    return reduced if reduced and reduced.casefold()!=query.strip().casefold() else None

@dataclass(frozen=True)
class RetrievalResult:
    query: str
    purpose: str
    hits: tuple
    requested_limit: int
    attempts: int
    mode: str
    warning: str
    assessment: EvidenceAssessment | None
    # Candidate selection is not an answerability certification.
    absence_reason: str | None
