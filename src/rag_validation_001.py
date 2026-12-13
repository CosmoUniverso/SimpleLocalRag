"""Experimental comparison-only percentage spelling and explicit clause scope.

No numerical conversion, no citation invention, no source/prompt mutation.
The existing RC validator remains authoritative; this is not entailment.
"""
import re
from decimal import Decimal
from src.evidence_verifier import claim_units
from src.consolidated_generation_0268 import validate_answer as baseline
from src.native_output import reject_protocol_reasoning_0268

# Only digit-form explicit percentages. Never turn percentage points, fractions,
# bare numbers, dates, or number words into measurements.
_PERCENT = re.compile(r'(?<![\w.,+−–-])([+−–-]?\d+(?:[.,]\d+)?)[ \t]+(?:percento|per[ \t]+cento)(?!\w)', re.I)
# Percentage points are a separate quantity, not a percent. The historical
# measurement regex does not recognize this written unit.
_POINTS = re.compile(r'(?<![\w.,+−–-])([+−–-]?\d+(?:[.,]\d+)?)[ \t]+punt[oi][ \t]+percentual[ei](?!\w)', re.I)
_REFS = re.compile(r'\[(F\d+)\]')


def _points(text):
    return {Decimal(m[1].replace('−','-').replace('–','-').replace(',','.')) for m in _POINTS.finditer(text)}


# Only an explicit citation immediately before a semicolon closes a clause.
# Do not split lists, bare semicolons or a citation group into separate facts.
_CLAUSE = re.compile(r'(\[F\d+\])[ \t]*;[ \t]*(?=\S)')


def comparison_text(text):
    return _PERCENT.sub(lambda m: m[1] + '%', text)


def validate_answer(answer, passages, original_check, *, scoped=True):
    if not isinstance(answer, str) or len(answer.strip()) > 4000:
        return baseline(answer, passages, original_check)
    reject_protocol_reasoning_0268(answer)
    # The unmodified original excerpt and ref are still passed to the actual
    # source check. Do not normalize a literal quote or the source on disk.
    normalized = comparison_text(answer)
    if scoped:
        normalized = _CLAUSE.sub(r'\1.\n', normalized)
    normalized_passages = [dict(p, text=comparison_text(p['text'])) for p in passages]
    reason = baseline(normalized, normalized_passages, original_check)
    if reason != 'accepted_unverified_semantics' or not _POINTS.search(normalized):
        return reason
    # Reuse the baseline's citation-only line association. No change to source
    # identity, and no new fallback if the baseline rejected the response.
    from src.release_generation_0267 import _CITATION_LINE
    units = claim_units(_CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2), normalized.strip()))
    texts = {p['ref']:p['text'] for p in passages}
    for unit in units:
        wanted = _points(unit)
        if wanted and not wanted <= set().union(*(_points(texts[r]) for r in _REFS.findall(unit))):
            return 'unsupported_quantity'
    return reason
