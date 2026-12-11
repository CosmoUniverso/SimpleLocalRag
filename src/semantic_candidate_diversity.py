"""Bounded diversity for *exploratory* semantic source discovery.

Dense nearest-neighbor lists can be flooded by near-identical notes exported
many times. Keep the highest-scoring representative of each near-duplicate
cluster in the first pass; append every remaining hit in original order, so no
source is silently dropped. This improves *candidate coverage*, not semantic
understanding or factual confidence. Precise search must not use this pass.
"""
from __future__ import annotations

import re

# Document-reference boilerplate is ignored only in the redundancy signature,
# never in the original source or index. Technical numbers elsewhere remain.
_REFERENCE = re.compile(
    r"\b(?:riferimento\s+(?:pratica|fascicolo)|numero\s+protocollo|"
    r"id\s+documento)\s*[:#-]?\s*[a-z0-9-]+\b", re.IGNORECASE
)
_DOC_HEADER = re.compile(r"^\s*[^.!?\n]{2,80}\s+\d{4,7}\.\s*", re.IGNORECASE)
_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_NEGATIONS = {"non", "nessun", "nessuna", "senza", "mai", "assente", "assenti", "vietato", "vietata"}


def _signature(text: str):
    tokens = [tok.lower() for tok in _WORDS.findall(_DOC_HEADER.sub("", _REFERENCE.sub("", text)))]
    # Ignore short document headings, but never strip content numbers.
    if len(tokens) >= 5:
        features = {" ".join(tokens[i:i + 3]) for i in range(len(tokens) - 2)}
    else:
        features = set(tokens)
    return features, frozenset(tok for tok in tokens if tok in _NEGATIONS), frozenset(
        tok for tok in tokens if tok.isdecimal()
    )


def _near_duplicate(a, b, *, threshold: float):
    a_words, a_neg, a_nums = a
    b_words, b_neg, b_nums = b
    # A voltage, year or quantity difference may change the entire meaning.
    if a_neg != b_neg or a_nums != b_nums or not a_words or not b_words:
        return False
    overlap = len(a_words & b_words)
    union = len(a_words | b_words)
    return overlap / union >= threshold


def diversify_semantic_candidates(hits: list[dict], *, min_unique: int = 30,
                                  duplicate_threshold: float = 0.58, query: str = "") -> list[dict]:
    """Prioritize different passages; return ALL hits including duplicates.

    Input must already be ordered by actual embedding score. Original dicts,
    scores, citations, and relative within-cluster ranking are preserved.
    Avoid O(N**2) comparisons by caching only selected representatives, with
    a fixed cap. This is a candidate-preparation heuristic, not a reranker.
    """
    if not hits:
        return []
    # When a user specifies numbers, prefer literal ranking. Distinct IDs or
    # measurements can be what the user is attempting to find.
    if re.search(r"\d", query):
        return list(hits)
    if not 0 < duplicate_threshold <= 1:
        raise ValueError("Soglia duplicati non valida")
    unique, duplicate, signatures = [], [], []
    # Cap representatives for predictable work even with large libraries.
    target = max(1, min(128, int(min_unique)))
    for hit in hits:
        fingerprint = _signature(str(hit.get("text", "")))
        if (len(unique) < target and not any(
            _near_duplicate(fingerprint, seen, threshold=duplicate_threshold)
            for seen in signatures
        )):
            unique.append(hit)
            signatures.append(fingerprint)
        else:
            duplicate.append(hit)
    return unique + duplicate
