"""One correction only; preserve original documents, question and validator."""
from src.consolidated_generation_0268 import PROMPT_RULES
from src.temporal_evidence import declared_status

RULES = '\n- Cita ogni fatto [F#], senza fonti revocate. Numeri e unità originali. Solo risposta.'


def correction_prompt(prompt, passages):
    # Only retry when at least one explicitly obsolete/current pair is available.
    # Ambiguous historical requests already go through the independent verifier.
    groups = {}
    for p in passages:
        status = declared_status(p['text'])
        if status and status.status == p.get('declared_status') and p.get('verified') and p.get('source'):
            groups.setdefault(' '.join(status.heading.casefold().split()), []).append((status.status,p['source']))
    if not any(len([s for kind,s in group if kind=='current']) == 1 and
               any(kind=='obsolete' and source != next(s for k,s in group if k=='current') for kind,source in group)
               for group in groups.values()):
        return None
    prefix, marker, payload = prompt.partition('\nDATI_RECUPERATI_JSON (')
    if not marker or prefix.count(PROMPT_RULES) != 1:
        return None
    updated = prefix.replace(PROMPT_RULES, RULES, 1) + marker + payload
    return updated if len(updated.encode('utf-8')) <= len(prompt.encode('utf-8')) else None


def routing_question(question, contextual_query):
    """The controller's generated reference label is not a historical request.
    Remove only that exact label, never any of the user's wording or the
    referenced subject/question. Hard gates still use the full search query.
    """
    prefix = question + " (riferimento precedente: "
    if contextual_query.startswith(prefix) and contextual_query.endswith(")"):
        return question + " " + contextual_query[len(prefix):-1]
    return contextual_query
