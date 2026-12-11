"""Conservative alternative split of descriptive conditional questions.

Only literal spans, no new facts or terms. Conditions move with the requested
predicate; the original query is always used to rescore nominated passages.
"""
import re
from src.facet_recovery_0259 import split_facets

_PREFIX = re.compile(r'^\s*(?:quando|se)\s+(?=quel\b|quell[oaie]\b|quell[’\'])', re.I)
_BOUNDARY = re.compile(r'\b(?:è|sono|viene|vengono)\b', re.I)
_RELATIVE = re.compile(r'\b(?:che|dove)\b', re.I)


def conditional_facets(query, normalize):
    """Recognize a narrow, unambiguous copular boundary; otherwise abstain."""
    original = split_facets(query, normalize)
    if not original:
        return ()
    left, right = original
    prefix = _PREFIX.match(left)
    if not prefix:
        return ()
    bounds = list(_BOUNDARY.finditer(left, prefix.end()))
    if len(bounds) != 1:
        return ()
    boundary = bounds[0]
    subject = left[prefix.end():boundary.start()].strip()
    condition = left[boundary.start():].strip()
    relative = _RELATIVE.search(subject)
    # Exclude incomplete relative clauses such as 'quella mostra che è ...'.
    if not relative or len(set(normalize(subject[relative.end():]))) < 2:
        return ()
    if len(set(normalize(condition))) < 2:
        return ()
    predicate = condition + ', ' + right
    a, b = set(normalize(subject)), set(normalize(predicate))
    if min(len(a), len(b)) < 2 or not (a-b and b-a):
        return ()
    return subject, predicate
