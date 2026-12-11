"""Conservative opt-in lexical guard for vague, non-anchored local searches."""
from __future__ import annotations

import re

_MEMORY_DESCRIPTION = re.compile(r"^\s*(?:c[’']era|c[’']erano|era\s+una?\s+(?:cosa|progetto|documento)|mi\s+sembra\s+che)\b", re.I)

def memory_like_description(question: str) -> bool:
    """Detect incomplete-memory openers without changing frozen baseline planning."""
    return bool(_MEMORY_DESCRIPTION.search(str(question)))


def lexical_reserve_ids(hits: list[dict], *, max_hits: int = 6) -> list[int]:
    """Return only independently found chunks with >=2 exact meaningful terms.

    No invented candidates, no document identifiers outside the local index.
    Quotas apply to the neural pool, not the final top-k.
    """
    if not 0 <= max_hits <= 16:
        raise ValueError("Quota lessicale non valida")
    if max_hits == 0:
        return []
    selected = []
    seen = set()
    for hit in hits:
        cid = hit.get("id")
        overlap = hit.get("exact_overlap", 0)
        if type(cid) is int and type(overlap) in (int, float) and overlap >= 2 and cid not in seen:
            selected.append(cid)
            seen.add(cid)
            if len(selected) >= max_hits:
                break
    return selected
