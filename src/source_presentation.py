"""Read-only, privacy-safe classification of retrieval candidates in the GUI.

Only references whose original excerpt passed the verifier may be presented as
verified citations. This module never infers factual support from a score.
"""
from __future__ import annotations
import re

_REF = re.compile(r"\bF([1-9][0-9]*)\b")


def cited_card_refs(reference: str, verified_refs=()) -> tuple[str, ...]:
    """Return cited+verified F-IDs contained in a rendered source-card reference."""
    valid = {str(item) for item in verified_refs if re.fullmatch(r"F[1-9][0-9]*", str(item))}
    return tuple(dict.fromkeys('F' + n for n in _REF.findall(str(reference)) if 'F' + n in valid))
