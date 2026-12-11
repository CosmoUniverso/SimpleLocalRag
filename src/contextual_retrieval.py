"""Deterministic, extractive retrieval-only representations (0240 v1).

No generated facts, external data, or cross-document context. Original chunks
are never modified. The filename and marked headings are discovery hints only.
"""
from collections import defaultdict
from pathlib import PurePosixPath
from src.audit_retrieval import chunk_heading
from src.streaming_process import GenerationCancelled


def contextual_chunks(chunks, *, cancel_event=None):
    groups = defaultdict(list)
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
    for chunk in chunks:
        check()
        groups[chunk['source_file']].append(chunk)
    result = []
    for source, parts in sorted(groups.items()):
        check()
        ordered = sorted(parts, key=lambda c: (c.get('page_number') or 0,
                                                c.get('chunk_index') or 0, c['id']))
        label = PurePosixPath(str(source).replace('\\', '/')).stem
        label = ' '.join(label.replace('_', ' ').split())[:100]
        # Only a heading at the beginning of a chunk is considered reliable.
        first = chunk_heading(ordered[0]['text']) or ''
        title = first if first.startswith('# ') else ''
        heading = ''
        for chunk in ordered:
            check()
            heading = chunk_heading(chunk['text']) or heading
            context = list(dict.fromkeys(x for x in (label, title[:110], heading[:110]) if x))
            prefix = ' | '.join(context)[:240]
            result.append({'id': chunk['id'], 'text': prefix + '\n\n' + chunk['text'] if prefix else chunk['text']})
    return result


def contextual_rank(hits):
    """Suppress tied rankings: repeated headings alone are not useful signals."""
    if len(hits) > 1 and hits[0][1] - hits[min(11, len(hits)-1)][1] < .005:
        return []
    return [cid for cid, _ in hits]


class ContextualLexicalIndex:
    """Volatile, separate BM25 over the derived text; never modifies originals.

    A context vote requires a meaningful query token inherited from context
    AND a query token in the actual passage. No repeated vote for a passage
    which only matches the same tokens as original BM25.
    """
    def __init__(self, chunks, normalize, *, cancel_event=None):
        from src.bm25 import BM25Index
        originals = {c['id']: c['text'] for c in chunks}
        derived = contextual_chunks(chunks, cancel_event=cancel_event)
        self.ids = []
        self.original_terms = []
        tokens = []
        for c in derived:
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled()
            self.ids.append(c['id'])
            self.original_terms.append(set(normalize(originals[c['id']])))
            tokens.append(normalize(c['text']))
        self.index = BM25Index(tokens)
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()

    def search(self, words, *, allowed_ids=None, limit=64, cancel_event=None):
        from heapq import nsmallest
        words = set(words)
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
        if not words or limit <= 0:
            return []

        def candidates():
            for i in self.index.candidate_indices(words):
                if cancel_event is not None and cancel_event.is_set():
                    raise GenerationCancelled()
                cid = self.ids[i]
                if allowed_ids is not None and cid not in allowed_ids:
                    continue
                original = self.original_terms[i]
                if not (words & original) or not ((words - original) & self.index.term_freqs[i].keys()):
                    continue
                yield (-self.index.score(words, i), cid)

        return [cid for _, cid in nsmallest(min(limit, 64), candidates())]
