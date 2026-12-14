"""Experimental citation scopes, not a proof of semantic entailment.

A terminal citation may cover a preceding sentence on the same line only if
the whole consecutive group is present in the single cited passage. Never propagate
across lines, explicit citation boundaries or multiple source references.
Canonical epistemic notices contain no factual assertions; other notices stay
subject to the ordinary gate. `shared` is an ablation, NOT a runtime profile.
"""
import re
from src.evidence_verifier import ABSTAIN, claim_units
from src.rag_validation_002 import _REF

_NOTICE = {ABSTAIN.casefold(), (ABSTAIN+' per il resto').casefold()}


def _sentence_key(text):
    return ' '.join(text.strip().rstrip('.!?').split())


def consecutive_literal(units, source):
    wanted = [_sentence_key(_REF.sub('', u)) for u in units]
    actual = [_sentence_key(u) for u in claim_units(source)]
    return bool(all(wanted)) and any(actual[i:i+len(wanted)] == wanted
                                     for i in range(len(actual)-len(wanted)+1))


def scoped_units(normalized, passages, *, policy='literal'):
    if policy == 'notice':
        return claim_units(normalized)
    if policy not in ('literal', 'shared'):
        raise ValueError('Unknown scope policy')
    byref = {p['ref']: p['text'] for p in passages}
    result = []
    for line in normalized.splitlines():
        pending = []
        for unit in claim_units(line):
            cited = set(_REF.findall(unit))
            if not cited:
                pending.append(unit)
                continue
            if pending:
                # Explicit terminal references only; no forward inheritance.
                terminal = re.search(r'(?:\[F[1-9]\d*\]\s*)+[.!?]?\s*$', unit)
                ref = next(iter(cited)) if len(cited) == 1 else None
                shared = terminal and ref in byref and (policy == 'shared' or
                            consecutive_literal([*pending, unit], byref[ref]))
                result.extend(f'{prev} [{ref}]' if shared else prev for prev in pending)
                pending.clear()
            result.append(unit)
        result.extend(pending)
    # Only trailing canonical notice, after at least one explicitly cited fact.
    # Keep total-unit limits in the caller, including the notice.
    return result


def epistemic_notice(unit):
    return unit.strip().rstrip('.').casefold() in _NOTICE
