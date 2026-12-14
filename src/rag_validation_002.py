"""Experimental single-pass validation: integrity, unresolved evidence, not entailment.

No inference, no answer repair, no storage mutation. A passed check is NOT
proof that the answer is true, relevant, complete, or even entailed.
"""
from dataclasses import dataclass
import re
from src.adaptive_search import numeric_anchors
from src.evidence_verifier import ABSTAIN, claim_units, quantitative_support
from src.native_output import reject_protocol_reasoning_0268, reject_unmarked_reasoning
from src.release_generation_0267 import _CITATION_LINE
from src.rag_validation_001 import comparison_text as percent_text, _points, _CLAUSE
from src.time_quantity_0268 import comparison_text as time_text, quantities
from src.temporal_evidence import declared_status, intent
from src.consolidated_generation_0268 import _OLD, _NOT_CURRENT, _NEGATED_OLD, _CURRENT

ACCEPT = 'accepted_unverified_semantics'
_REF = re.compile(r'\[(F[1-9]\d*)\]')
_REF_LIKE = re.compile(r'\[\s*F\d+[^\]\n]*\]', re.I)
_PROTOCOL = re.compile(r'^\s*(?:```(?:json)?\s*)?\{\s*"(?:supportato|unita|risposta|prove)"\s*:', re.I)
_CONTRAST = re.compile(r'\b(?:ma|però|tuttavia)\b', re.I)

@dataclass(frozen=True)
class Decision:
    reason: str
    category: str
    literal_units: int = 0
    units: int = 0
    original_checks: int = 0

    @property
    def accepted(self):
        return self.reason == ACCEPT


def _comparison(text):
    return time_text(percent_text(text))


def _literal(text):
    # Equality of full units, not substring matching (which can omit negation).
    return ' '.join(text.casefold().strip().rstrip('.!?').split())


def _unit_literal(clean, texts):
    value = _literal(clean)
    return bool(value) and any(value == _literal(part) for text in texts
                               for part in claim_units(text))


def assess(answer, passages, original_check, *, question='', temporal=True, scope_policy=None, quantity_view=None):
    """One traversal of claim units, one original proof per used ref.

    `integrity_error` describes an established contract/provenance failure;
    `unresolved` means the detector cannot establish required support, not
    that a factual claim has been proved false. `semantic_unverified` is a
    passing operational gate, not a semantic verification result.
    """
    checked = set()
    literal = 0
    units = []
    def result(reason, category):
        return Decision(reason, category, literal, len(units), len(checked))
    if not isinstance(answer, str) or not answer.strip() or len(answer.strip()) > 4000:
        return result('invalid_answer', 'integrity_error')
    reject_protocol_reasoning_0268(answer)
    reject_unmarked_reasoning(answer)
    if answer.strip().rstrip('.') == ABSTAIN:
        return result('model_abstained', 'model_abstention')
    if _PROTOCOL.match(answer):
        return result('invalid_answer', 'integrity_error')
    # Preserve the contract; do not silently reinterpret citation groups.
    if any(not _REF.fullmatch(m[0]) for m in _REF_LIKE.finditer(answer)):
        return result('citation_syntax_unresolved', 'unresolved')
    normalized = _CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2), answer.strip())
    normalized = _CLAUSE.sub(r'\1.\n', normalized)
    units = claim_units(normalized)
    if not units or len(units) > 12:
        return result('invalid_answer', 'integrity_error')
    if scope_policy is not None:
        from src.rag_scope_005 import scoped_units, epistemic_notice
        if scope_policy != 'notice':
            units = scoped_units(normalized, passages, policy=scope_policy)
    if not units or len(units) > 12:
        return result('invalid_answer', 'integrity_error')
    refs = {p['ref']: p for p in passages}
    if len(refs) != len(passages):
        return result('duplicate_references', 'integrity_error')
    prepared = {}
    old_units = []
    current_refs = set()
    for i, unit in enumerate(units):
        cited = set(_REF.findall(unit))
        clean = _REF.sub('', unit)
        if not re.search(r'\w', clean):
            return result('invalid_answer', 'integrity_error')
        if not cited:
            if (scope_policy is not None and i == len(units)-1 and checked
                    and epistemic_notice(unit)):
                continue
            return result('uncited_unit', 'unresolved')
        if not cited <= refs.keys():
            return result('invalid_citations', 'integrity_error')
        for ref in sorted(cited):
            if ref in checked:
                continue
            item = refs[ref]
            quote = item.get('exact_quote')
            if not item.get('verified') or not quote or not original_check(ref, quote):
                return result('original_mismatch', 'integrity_error')
            checked.add(ref)
            status = declared_status(item['text']) if temporal or item.get('declared_status') else None
            if item.get('declared_status') and (not status or item['declared_status'] != status.status):
                return result('status_metadata_unresolved', 'unresolved')
            comparison = item['text']
            if quantity_view is not None:
                from src.rag_quantity_006 import normalize
                is_pdf = str(item.get('source','')).lower().endswith('.pdf')
                normalized_comparison = normalize(comparison,pdf_wrap=is_pdf)
                if normalized_comparison != comparison:
                    original_view = quantity_view(ref)
                    # No newly normalized pair without the same visible original
                    # layout; do not make a paragraph break into a space.
                    if original_view is not None:
                        comparison = original_view
            prepared[ref] = (_comparison(comparison), status)
        texts = [prepared[r][0] for r in cited]
        if quantity_view is not None:
            from src.rag_quantity_006 import normalize
            clean_cmp = _comparison(normalize(clean))
        else:
            clean_cmp = _comparison(clean)
        if (not numeric_anchors(clean_cmp) <= set().union(*(numeric_anchors(t) for t in texts))
                or not quantitative_support(clean_cmp, texts)
                or not quantities(clean_cmp) <= set().union(*(quantities(t) for t in texts))
                or not _points(clean_cmp) <= set().union(*(_points(t) for t in texts))):
            return result('quantity_support_unresolved', 'unresolved')
        literal += _unit_literal(clean, [refs[r]['text'] for r in cited])
        old = {r for r in cited if prepared[r][1] and prepared[r][1].status == 'obsolete'}
        if old:
            marker = _OLD.search(clean)
            # Attribution is an operational contract, not a negation parser.
            if (old != cited or not marker or _NEGATED_OLD.search(clean)
                    or _CURRENT.search(_NOT_CURRENT.sub('', clean))
                    or _CONTRAST.search(clean[marker.end():])):
                return result('temporal_attribution_unresolved', 'unresolved')
            old_units.extend(old)
        else:
            current_refs.update(r for r in cited if prepared[r][1] and prepared[r][1].status == 'current')
    if old_units and intent(question) != 'historical':
        # Do not use a historical value alone as the answer to an unspecified,
        # present, anchored or comparative request. Require a separately cited,
        # unique current counterpart, same explicit heading, different source.
        statuses = {r: declared_status(p['text']) for r,p in refs.items()}
        def heading(s): return ' '.join(s.heading.casefold().split())
        for ref in set(old_units):
            old = prepared[ref][1]
            current = [r for r,s in statuses.items() if s and s.status == 'current' and heading(s) == heading(old)]
            if (len(current) != 1 or current[0] not in current_refs
                    or not refs[ref].get('source') or not refs[current[0]].get('source')
                    or refs[ref]['source'] == refs[current[0]]['source']):
                return result('temporal_counterpart_unresolved', 'unresolved')
    return result(ACCEPT, 'semantic_unverified')


def validate_answer(answer, passages, original_check, *, question=''):
    return assess(answer, passages, original_check, question=question).reason
