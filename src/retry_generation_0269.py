"""One corrective inference, same evidence and validation, never a downgrade."""
from src.consolidated_generation_0268 import PROMPT_RULES

RETRY_RULES = '\n- Risposta breve [F#] per ogni fatto; numeri/unità letterali; revocate solo come tali.'
RETRY_REASONS = frozenset({'invalid_answer', 'unsupported_quantity'})


def correction_prompt(prompt):
    # Only alter the trusted instruction prefix, never documents or question.
    prefix, marker, payload = prompt.partition('\nDATI_RECUPERATI_JSON (')
    if not marker or prefix.count(PROMPT_RULES) != 1:
        return None
    result = prefix.replace(PROMPT_RULES, RETRY_RULES, 1) + marker + payload
    # Preserve the context packing budget; do not silently truncate evidence.
    return result if len(result.encode('utf-8')) <= len(prompt.encode('utf-8')) else None
