"""Bounded temporal counterpart recall, not a truth or answerability decision.

Only already eligible candidates from the ORIGINAL query can be reserved.
Keep the historical evidence visible; never infer supersession from filenames.
"""
from collections import defaultdict
from src.temporal_evidence import declared_status, intent, _sentences
from src.streaming_process import GenerationCancelled


def reserve_current(query, selected, eligible, normalize, *, limit, excluded=(), cancel_event=None):
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
    check()
    if limit < 2 or not selected or intent(query) not in ('current', 'unspecified'):
        return selected, []
    excluded = set(excluded)
    groups = defaultdict(list)
    # Full eligible pool needed to detect competing current declarations.
    for i, hit in enumerate(eligible):
        if i % 64 == 0: check()
        status = declared_status(hit['text'])
        if not status or hit['id'] in excluded: continue
        key = ' '.join(status.heading.casefold().split())
        terms = set(normalize(status.heading)) - set(normalize('capitolo sezione appendice chapter section'))
        if len({t for t in terms if not any(c.isdigit() for c in t)}) < 2: continue
        groups[key].append((hit, status))
    selected_ids = {h['id'] for h in selected}
    selected_sources = {h['source_file'] for h in selected}
    for old in selected:
        check()
        status = declared_status(old['text'])
        if not status or status.status != 'obsolete' or old.get('evidence_bundle'): continue
        group = groups.get(' '.join(status.heading.casefold().split()), [])
        current = [(h,s) for h,s in group if s.status == 'current']
        if len(current) != 1: continue
        new, ns = current[0]
        if new['id'] in selected_ids or new['source_file'] in selected_sources or new.get('evidence_bundle'): continue
        # Query terms may be entirely paraphrased. Require literal topical
        # overlap between source passages instead; this only reserves a slot.
        a = _sentences(status.body, normalize)
        b = _sentences(ns.body, normalize)
        if not any(len(x & y) >= 3 and len(x & y)/max(1,len(x | y)) >= .4 for x in a for y in b): continue
        if len(selected) < limit:
            return list(selected) + [new], [new['id']]
        # Never evict the head, a declared version or a bundled passage.
        for i in range(len(selected)-1, 0, -1):
            victim = selected[i]
            if victim.get('evidence_bundle') or declared_status(victim['text']): continue
            return list(selected[:i])+[new]+list(selected[i+1:]), [new['id']]
    return selected, []
