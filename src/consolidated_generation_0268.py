"""Conservative 0267 refinement: allow explicit obsolete-status attribution.
No automatic repair of facts, no downgrade from a failed verifier.
The ordinary path still does not constitute semantic entailment verification.
"""
import re
from src.release_generation_0267 import requires_verification, validate_answer as validate_0267, _CITATION_LINE
from src.evidence_verifier import claim_units
from src.temporal_evidence import declared_status

PROMPT_RULES = '\n- Cita ogni fatto [F#]. Numeri e unità originali. Solo risposta; revocate solo come tali.'
_REFS = re.compile(r'\[(F\d+)\]')
# Allow an explicit status disclaimer, not arbitrary past-tense inference.
# Full exact status is derived from the source, not a filename or score.
_OLD = re.compile(r'\b(?:revocat[oaie]|abrogat[oaie]|superat[oaie])\b', re.I)
_NOT_CURRENT = re.compile(r'\bnon\s+(?:è\s+|sono\s+)?(?:più\s+)?(?:applicabil[ei]|vigent[ei]|in vigore)(?:\s+oggi)?\b', re.I)
_NEGATED_OLD = re.compile(r'\bnon\s+(?:è\s+|sono\s+)?(?:revocat[oaie]|abrogat[oaie]|superat[oaie])\b',re.I)
_PAST_ATTR = re.compile(r'\b(?:riportava|riportavano|durava|duravano|prevedeva|prevedevano|era|erano|indicava|indicavano|consentiva|consentivano|richiedeva|richiedevano|compariva|comparivano)\b',re.I)
_CURRENT = re.compile(r'\b(?:vigent[ei]|in vigore|applicabil[ei]|oggi|attualmente|adesso)\b', re.I)

def _status(p):
    s = declared_status(p['text'])
    if s and s.status == p.get('declared_status'):
        return (' '.join(s.heading.casefold().split()), s.status)
    return None


def validate_answer(answer, passages, original_check):
    from src.native_output import reject_protocol_reasoning_0268
    if isinstance(answer, str):
        reject_protocol_reasoning_0268(answer)
    result = validate_0267(answer, passages, original_check)
    if result not in ('accepted_unverified_semantics','obsolete_citation_0267','unsupported_quantity'):
        return result
    # Apply exact number-word equivalence only to explicit time quantities,
    # per cited claim unit. This also rejects same-number/different-unit cases
    # missed by the old digit-only check. No mutation of returned evidence.
    from src.time_quantity_0268 import comparison_text, quantities
    normalized = _CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2), answer.strip())
    by_ref = {p['ref']:p for p in passages}
    for unit in claim_units(normalized):
        cited=set(_REFS.findall(unit))
        if not cited or not cited <= by_ref.keys():
            return 'invalid_citations'
        if not quantities(unit) <= set().union(*(quantities(by_ref[r]['text']) for r in cited)):
            return 'unsupported_quantity'
    if result == 'unsupported_quantity':
        result = validate_0267(comparison_text(answer),
            [dict(p,text=comparison_text(p['text'])) for p in passages], original_check)
    if result != 'obsolete_citation_0267':
        return result
    # The 0267 result means every original, reference and quantity check passed.
    # Permit ONLY a separate explicit obsolete-status attribution plus a
    # separately cited, unique current counterpart of the same heading.
    # No mixed current/obsolete citations in a unit; no orphan old reference.
    normalized = _CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2), answer.strip())
    by_ref = {p['ref']:p for p in passages}
    statuses = {r:_status(p) for r,p in by_ref.items()}
    old_units=[]; current_refs=set()
    for unit in claim_units(normalized):
        cited=set(_REFS.findall(unit))
        old={r for r in cited if by_ref[r].get('declared_status')=='obsolete'}
        if not old:
            current_refs.update(r for r in cited if statuses[r] and statuses[r][1]=='current')
            continue
        # Status must be explicit, not simply past tense. Forbid positive
        # present-validity terms and mixed citations. "non applicabile oggi"
        # is a permitted explicit qualification, not evidence of current fact.
        text=_REFS.sub('',unit)
        cleaned=_NOT_CURRENT.sub('',text)
        if (old != cited or not _OLD.search(text) or _NEGATED_OLD.search(text)
                or not (_NOT_CURRENT.search(text) or _PAST_ATTR.search(text))
                or _CURRENT.search(cleaned)
                or re.search(r'\b(?:ma|però|tuttavia)\b', text[_OLD.search(text).end():], re.I)):
            return result
        old_units.extend(old)
    for ref in old_units:
        status=statuses[ref]
        if not status or status[1]!='obsolete':return result
        current=[r for r,s in statuses.items() if s==(status[0],'current')]
        if len(current)!=1 or current[0] not in current_refs or not by_ref[ref].get('source') or not by_ref[current[0]].get('source') or by_ref[ref]['source']==by_ref[current[0]]['source']:
            return result
    return 'accepted_unverified_semantics' if old_units else result
