"""Standalone intent handling and grounded, exploratory semantic source selection.

The ranking is model-dependent. Similarity is not a probability of truth.
Do not substitute word overlap for actual embeddings in this mode.
"""
from __future__ import annotations

import re
from pathlib import Path

BREADTH_THRESHOLDS = {"precise": 0.55, "balanced": 0.35, "explore": 0.12}

_META_PREFIX = re.compile(
    r"^\s*(?:(?:parlami|raccontami|spiegami|descrivimi)\s+(?:(?:di|del|dello|della|dei|degli|delle)\s+|dell['’])|"
    r"(?:mi\s+)?ricord\w*\s+(?:che\s+)?(?:c['’]era|era|si\s+parlava|diceva|c['’]è\s+scritto)?\s*|"
    r"(?:controlla|controllami|cerca|trova|verifica|vedi|dimmi)\s+(?:se\s+)?(?:nei\s+documenti\s+)?"
    r"(?:c['’]è\s+)?(?:scritto\s+)?(?:qualcosa\s+)?(?:di\s+)?(?:simile\s+)?(?:a\s+)?|"
    r"(?:qualcosa\s+)?(?:di\s+)?simile\s+(?:a\s+)?(?:questo\s*[:\-]?\s*)?)",
    re.IGNORECASE,
)
_META_CARRY = re.compile(
    r"^(?:c['’]era\s+)?(?:scritto\s+)?(?:qualcosa\s+(?:del\s+tipo|come|simile\s+a)\s+|"
    r"(?:come|di\s+questo|questo)\s+)+",
    re.IGNORECASE,
)
_QUOTED = re.compile(r'["“«](.{3,16000}?)["”»]', re.DOTALL)


def extract_meaning(query: str) -> str:
    """Keep the remembered concept rather than chat/command boilerplate."""
    text = str(query).strip()
    quoted = _QUOTED.findall(text)
    if quoted:
        # A sufficiently specific quotation is better than generic request text.
        meaningful = [item.strip() for item in quoted if len(item.strip()) >= 5]
        if meaningful:
            return max(meaningful, key=len)
    current = text
    for _ in range(2):
        reduced = _META_PREFIX.sub("", current, count=1)
        reduced = _META_CARRY.sub("", reduced, count=1).strip(" \t\n.:;,-")
        if reduced == current or not reduced:
            break
        current = reduced
    return current or text


def validate_discovery_options(limit: int, breadth: str) -> tuple[int, str]:
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("Il numero di risultati deve essere fra 1 e 30")
    if breadth not in BREADTH_THRESHOLDS:
        raise ValueError("Ampiezza ricerca non supportata")
    return limit, breadth


def diverse_semantic_matches(hits: list[dict], limit: int) -> list[dict]:
    """Return diverse documents first, then additional passages, without losing rank.

    Exact top-k similarities are preserved; this never invents confidence.
    """
    chosen, extras, used_sources = [], [], set()
    for hit in hits:
        source = str(Path(hit["source_file"])).casefold()
        if source not in used_sources:
            chosen.append(hit)
            used_sources.add(source)
        else:
            extras.append(hit)
    return (chosen + extras)[:limit]
