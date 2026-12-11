"""Opt-in single-pass generation on the 0259 evidence path.

These deterministic checks are NOT an entailment proof. Risky explicit temporal
comparisons and bundles retain the original independent verifier. No fallback
from rejected verification to unverified generation.
"""
import re
from src.adaptive_search import numeric_anchors
from src.evidence_verifier import ABSTAIN, claim_units, quantitative_support
from src.temporal_evidence import declared_status, intent
from src.native_output import reject_unmarked_reasoning


def requires_verification(question, chunks):
    if intent(question) in ('historical', 'comparison') or any(c.get('evidence_bundle') for c in chunks):
        return True
    groups = {}
    for chunk in chunks:
        status = declared_status(chunk['text'])
        if status:
            scope = ' '.join(status.heading.casefold().split())
            groups.setdefault(scope, []).append(status.status)
    # Competing declared current sources or current/obsolete for the same scope.
    return any(len(states) > 1 for states in groups.values())


def validate_answer(answer, passages, original_check):
    if not isinstance(answer, str):
        return 'invalid_answer'
    answer = answer.strip()
    if answer == ABSTAIN:
        return 'model_abstained'
    reject_unmarked_reasoning(answer)
    units = claim_units(answer)
    if not units or len(units) > 12:
        return 'invalid_answer'
    refs = {p['ref']: p for p in passages}
    checked = set()
    for unit in units:
        cited = set(re.findall(r'\[(F\d+)\]', unit))
        if not cited or not cited <= refs.keys():
            return 'invalid_citations'
        texts = []
        for ref in cited:
            item = refs[ref]
            # Original excerpt verifies the source/locator, NOT the generated claim.
            if ref not in checked:
                quote = item.get('exact_quote')
                if not item.get('verified') or not quote or not original_check(ref, quote):
                    return 'original_mismatch'
                checked.add(ref)
            texts.append(item['text'])
        clean = re.sub(r'\[F\d+\]', '', unit)
        if not numeric_anchors(clean) <= set().union(*(numeric_anchors(t) for t in texts)) or not quantitative_support(clean, texts):
            return 'unsupported_quantity'
    return 'accepted_unverified_semantics'
