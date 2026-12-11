"""Experimental query-aware contiguous context packing. No retrieval or gold input."""
import json
import re


def encoded_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def _clip(text, budget, terms, normalize):
    """Budget includes JSON string escaping. Preserve contiguous original text."""
    if encoded_size(text) <= budget:
        return text
    if budget < encoded_size('…'):
        return ''
    # Use original offsets; neither rewrite facts nor concatenate noncontiguous fragments.
    starts = [0]
    ends = []
    for match in re.finditer(r'(?<=[.!?])\s+|\n+', text):
        ends.append(match.start())
        starts.append(match.end())
    ends.append(len(text))
    best = None
    for i, start in enumerate(starts):
        for end in ends[i:]:
            value = ('…' if start else '') + text[start:end] + ('…' if end < len(text) else '')
            if encoded_size(value) > budget:
                break
            if end <= start:
                continue
            hits = terms.intersection(normalize(text[start:end]))
            score = (len(hits), end-start, -start)
            if best is None or score > best[0]:
                best = (score, value)
    if best is not None:
        return best[1]
    # Single overlong sentence: explicit prefix truncation, exact UTF-8/JSON accounting.
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1)//2
        if encoded_size(text[:mid]+'…') <= budget:
            lo = mid
        else:
            hi = mid-1
    return text[:lo]+'…'


def pack_context(items, budget, query, normalize):
    """Return payload or None when even all source metadata cannot fit.

    Original order, F identifiers and all metadata are preserved. Reallocate
    unused short-item budget; select one contiguous sentence window per item.
    This does not decide which source is correct or whether a claim is supported.
    """
    if encoded_size(items) <= budget:
        return [dict(item) for item in items]
    result = [dict(item, text='') for item in items]
    remaining = budget - encoded_size(result)
    if remaining < 0:
        return None
    needs = [encoded_size(item['text'])-2 for item in items]
    allocations = [0]*len(items)
    active = set(range(len(items)))
    # Water filling: short chunks release unused allocation to longer ones.
    while active and remaining:
        share, extra = divmod(remaining, len(active))
        for order, i in enumerate(sorted(active)):
            amount = min(needs[i]-allocations[i], share+(order<extra))
            allocations[i] += amount
            remaining -= amount
        active = {i for i in active if allocations[i] < needs[i]}
    terms = set(normalize(query))
    for i, item in enumerate(items):
        result[i]['text'] = _clip(item['text'], allocations[i]+2, terms, normalize)
    assert encoded_size(result) <= budget
    return result
