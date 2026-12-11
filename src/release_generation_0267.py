"""Candidate ordinary generation, selected before inference. No entailment proof.
Keep historical/anchored requests, evidence bundles and competing current
versions on the independent path. For a current request an explicit single
current version plus obsolete alternatives is not an unresolved conflict.
"""
import re
from collections import defaultdict
from src.temporal_evidence import declared_status, intent
from src.hybrid_generation_0266 import validate_answer as validate_0266
from src.evidence_verifier import ABSTAIN, claim_units

PROMPT_RULES = ('\n- Cita ogni fatto [F#]. Numeri e unità originali. Solo risposta; non citare norme revocate.')


def requires_verification(question, chunks):
    if intent(question) not in ('current', 'unspecified') or any(c.get('evidence_bundle') for c in chunks):
        return True
    groups = defaultdict(list)
    for chunk in chunks:
        status = declared_status(chunk['text'])
        if status:
            groups[' '.join(status.heading.casefold().split())].append(status.status)
    return any(len(states) > 1 and states.count('current') != 1 for states in groups.values())


# A line containing only references belongs to the preceding statement. Do not
# invent citations for other statements or interpret arbitrary prose as a ref.
_CITATION_LINE = re.compile(r'\n[ \t]*((?:\[F\d+\][ \t]*)+)([.]?)[ \t]*(?=\n|$)')


def validate_answer(answer, passages, original_check):
    if not isinstance(answer, str):
        return 'invalid_answer'
    answer = answer.strip()
    if answer.rstrip('.') == ABSTAIN:
        return 'model_abstained'
    if len(answer) > 4000:
        return 'invalid_answer'
    # A judge-shaped protocol object is not a user-facing answer. Do not
    # extract its inner response or treat its embedded F references as prose.
    if re.match(r'^\s*(?:```(?:json)?\s*)?\{\s*"(?:supportato|unita|risposta|prove)"\s*:', answer, re.I):
        return 'invalid_answer'
    normalized = _CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2), answer)
    if any(not re.search(r"[\w]", re.sub(r"\[F\d+\]", "", unit)) for unit in claim_units(normalized)):
        return 'invalid_answer'
    reason = validate_0266(normalized, passages, original_check)
    if reason != 'accepted_unverified_semantics':
        return reason
    cited = set(re.findall(r'\[(F\d+)\]', normalized))
    # Use original declaration, not a prediction about legal validity. On the
    # ordinary current path never ground an assertion in an obsolete source.
    if any(p.get('declared_status') == 'obsolete' and p['ref'] in cited for p in passages):
        return 'obsolete_citation_0267'
    return reason
