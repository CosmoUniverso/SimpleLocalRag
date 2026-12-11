"""Opt-in release retrieval composition, shared with the 0283 benchmark."""
from src.temporal_evidence import prefer_current


def append_discovery(evidence, discovery, cap):
    if cap < len(evidence) or len({h['id'] for h in evidence}) != len(evidence):
        raise ValueError('Invalid original evidence or cap')
    out = list(evidence)
    seen = {h['id'] for h in out}
    for hit in discovery:
        if len(out) >= cap:
            break
        if hit['id'] not in seen:
            out.append(hit)
            seen.add(hit['id'])
    return out


def select(question, evidence, discovery, normalize, *, cancel_event=None):
    return prefer_current(question, append_discovery(evidence, discovery, 8), normalize,
                          cancel_event=cancel_event)
