"""Bounded, request-local memoization of pure lexical normalization.
No embedding, answer, index, or persistent cache; discard text on every exit.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_MAX_ENTRIES = 256
_MAX_CHARS = 65536
_MAX_TEXT = 4096
_active = ContextVar('slr_lexical_work_0258', default=None)


@contextmanager
def lexical_work(enabled):
    # Isolate nested requests too, even when the child is disabled.
    work = [{}, 0] if enabled else None
    token = _active.set(work)
    try:
        yield
    finally:
        if work is not None:
            work[0].clear()
        _active.reset(token)


def normalized(text, compute):
    work = _active.get()
    if work is None or type(text) is not str or len(text) > _MAX_TEXT:
        return compute(text)
    cache, used = work
    if text in cache:
        return list(cache[text])
    result = compute(text)
    if len(cache) < _MAX_ENTRIES and used + len(text) <= _MAX_CHARS:
        cache[text] = tuple(result)
        work[1] += len(text)
    return result
