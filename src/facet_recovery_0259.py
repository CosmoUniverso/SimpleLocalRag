"""Opt-in bounded retrieval of two explicit clauses of a descriptive query.

The same local embedding model is used for both clauses; their agreement is
not independent proof of relevance or entailment. Only original chunks can
enter the result, with a score computed on the complete original query.
"""
import re
from math import isfinite
from pathlib import Path
from src.temporal_evidence import declared_status, intent
from src.streaming_process import GenerationCancelled
from src.adaptive_search import plan_query

_DEICTIC = re.compile(r'\b(?:quel|quell[oaie]|quell[’\']|posto\s+dove|luogo\s+dove|ricord\w*|non\s+ricordo)\b', re.I)
_REQUEST = re.compile(r'\b(?:come|cosa|che cosa|quale|quali|quando|quanto|chi|perch[eé]|posson\w*|possiam\w*)\b', re.I)


def split_facets(query, normalize):
    """Only a single explicit clause boundary; never invent words or entities."""
    if not isinstance(query, str) or not 1 <= len(query) <= 500:
        return ()
    if intent(query) not in ('current', 'unspecified') or plan_query(query).anchored:
        return ()
    if query.count(',') != 1 or re.search(r'[;\n"«»“”]', query):
        return ()
    left, right = (s.strip() for s in query.split(',', 1))
    if not _DEICTIC.search(left) or not _REQUEST.search(right):
        return ()
    a, b = set(normalize(left)), set(normalize(right))
    if min(len(a), len(b)) < 2 or not (a-b and b-a):
        return ()
    return left, right


def _check(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled()


def _score(value, minimum):
    return isinstance(value, (int, float)) and isfinite(value) and minimum <= value <= 1.000001


def _source(hit):
    return str(Path(hit['source_file'])).casefold()


def recover_facets(query, selected, chunks, facets, *, embed, search, check_identity,
                   minimum_score, limit, excluded=(), cancel_event=None, diagnostics=None):
    """Two full-index top-16 searches + one scoped original re-score at most.

    No RRF vote. Do not evict the first two positions, explicit versions,
    bundles, or replace a selected result if the two facets already agree
    on one of its original chunks. Do not use partial-query similarity as
    final evidence. A failed/ambiguous search leaves the input unchanged.
    """
    def reject(reason):
        if diagnostics is not None:
            diagnostics['outcome'] = reason
        return selected, []
    _check(cancel_event)
    if len(facets) != 2 or len(selected) < 2 or limit < 3:
        return reject('insufficient_input')
    tail = selected[-1]
    if len(selected) >= limit and (len(selected) <= 2 or tail.get('evidence_bundle') or declared_status(tail['text'])):
        return reject('protected_tail')
    existing = {h['id'] for h in selected}
    sources = {_source(h) for h in selected}
    blocked = set(excluded)
    ranks = []
    def lookup(text, n, allowed=None):
        _check(cancel_event); check_identity()
        v = embed(text)
        _check(cancel_event); check_identity()
        found = search(v, n, allowed)
        _check(cancel_event); check_identity()
        return found
    for part in facets:
        found = lookup(part, 16)
        ranks.append({cid: i for i,(cid,score) in enumerate(found[:16],1)
                      if cid in chunks and _score(score, minimum_score)})
    common = set(ranks[0]) & set(ranks[1])
    if diagnostics is not None:
        diagnostics.update(facet_candidates=[len(r) for r in ranks], common_candidates=len(common))
    if common & existing or any(_source(chunks[cid]) in sources for cid in common):
        return reject('already_represented')
    eligible = []
    for cid in common - blocked:
        hit = chunks[cid]
        state = declared_status(hit['text'])
        if hit.get('evidence_bundle') or (state and state.status == 'obsolete'):
            continue
        rank = (max(r[cid] for r in ranks),sum(r[cid] for r in ranks))
        eligible.append((rank,cid))
    if diagnostics is not None:
        diagnostics['eligible_candidates'] = len(eligible)
    if not eligible:
        return reject('no_eligible_consensus')
    eligible.sort()
    if len(eligible)>1 and eligible[0][0] == eligible[1][0]:
        return reject('ambiguous_consensus')
    # The full query is rescored against exactly the nominated original.
    cid = eligible[0][1]
    scored = lookup(plan_query(query).meaning, 1, {cid})
    if len(scored) != 1 or scored[0][0] != cid or not _score(scored[0][1],minimum_score):
        return reject('original_score_rejected')
    score = float(scored[0][1])
    hit = dict(chunks[cid], score=score, semantic_score=score,
               semantic_score_source='embedding principale',
               retrieval_kind='possibile corrispondenza (recupero a due aspetti)')
    _check(cancel_event); check_identity()
    if diagnostics is not None:
        diagnostics['outcome'] = 'nominated'
    return (list(selected)+[hit] if len(selected)<limit else list(selected[:-1])+[hit]), [cid]
