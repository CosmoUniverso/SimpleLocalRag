"""Conservative candidate-only Doc2Query policy. Never use derived similarity as evidence."""
from math import isfinite
from pathlib import Path
from src.temporal_evidence import declared_status, intent
from src.streaming_process import GenerationCancelled


def metadata_span(text, start, end):
    """Reject overlap with a recognized leading version declaration, not body facts."""
    status = declared_status(text)
    if status is None:
        return False
    body_start = len(text) - len(status.body)
    return start < body_start and end > 0


def reserve_hint(query, selected, eligible, hint_ids, *, minimum_score, cancel_event=None):
    """At most one tail substitution, using original primary similarity only.

    Keep original head, distinct sources, and declared versions. No promotion
    for historical/anchored requests, or when hints already have representation.
    Caller supplies original-ranked, scope/anchor/temporal-filtered candidates.
    """
    def check():
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
    check()
    hints = set(hint_ids)
    if not hints or len(selected) < 2 or intent(query) not in ('current', 'unspecified'):
        return selected, []
    selected_ids = {h['id'] for h in selected}
    if hints & selected_ids:
        return selected, []
    tail = selected[-1]
    if tail.get('evidence_bundle') or declared_status(tail['text']):
        return selected, []
    def primary_score(hit):
        value = hit.get('semantic_score')
        if (hit.get('semantic_score_source') == 'embedding principale'
                and isinstance(value, (int, float)) and isfinite(value)):
            return value
        return None
    threshold = primary_score(tail)
    if threshold is None:
        return selected, []
    threshold = max(minimum_score, threshold)
    sources = {str(Path(h['source_file'])).casefold() for h in selected}
    for i, hit in enumerate(eligible):
        if i % 64 == 0:
            check()
        if (hit['id'] not in hints or hit['id'] in selected_ids
                or str(Path(hit['source_file'])).casefold() in sources
                or hit.get('evidence_bundle')):
            continue
        score = primary_score(hit)
        status = declared_status(hit['text'])
        if score is None or score < threshold or (status and status.status == 'obsolete'):
            continue
        check()
        return list(selected[:-1]) + [hit], [hit['id']]
    check()
    return selected, []
