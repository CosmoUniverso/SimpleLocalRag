"""Request-local full-passage provenance, independent of semantic entailment.

Use the same original extraction as the citation locator; normalize whitespace
only. No persistent cache, no DB changes, no inference. A failed match means
provenance could not be established, not necessarily a stale document.
"""
from collections import OrderedDict
from pathlib import Path
from src.evidence_locator import _blocks
from src.chunking import chunk_text, chunk_structured_text
from src.pdf_watcher import stat_fingerprint
from src.streaming_process import GenerationCancelled

MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_TEXT_CHARS = 20_000_000
CACHE_CHARS = 4_000_000


def canonical(text):
    return ' '.join(text.split())


def contains_tokens(source, text):
    # Full whitespace-delimited tokens, retaining case, punctuation, signs and
    # decimals. Mid-token overlaps require exact chunk reconstruction instead.
    if not text:
        return False
    start = 0
    while True:
        i = source.find(text, start)
        if i < 0:
            return False
        end = i + len(text)
        if (i == 0 or source[i-1] == ' ') and (end == len(source) or source[end] == ' '):
            return True
        start = i + 1


def visible_prefix(full, shown):
    if not isinstance(shown, str) or not shown.strip():
        return False
    if shown == full:
        return True
    if not shown.endswith('…'):
        return False
    prefix = shown[:-1]
    return bool(prefix and full.startswith(prefix) and len(prefix) < len(full)
                and (prefix[-1].isspace() or full[len(prefix)].isspace()))


class PassageProof:
    """One instance per response; inputs are the actual prompt and original hits.

    Resolver must enforce the existing authorized root. A source/page cache is
    bounded and discarded after the response. A final revision check detects
    ordinary concurrent edits; it is not an atomic filesystem snapshot.
    """
    def __init__(self, chunks, passages, resolve, *, cancel_event=None, cache_chars=CACHE_CHARS):
        self.chunks = chunks
        self.passages = {p['ref']: p for p in passages}
        self.resolve = resolve
        self.cancel_event = cancel_event
        self.cache_chars = max(0, cache_chars)
        self.cache = OrderedDict()
        self.cached_chars = 0
        self.revisions = {}
        self.reconstructions = 0
        self.extractions = 0
        self.fingerprints = 0
        self.failure = None

    def _cancel(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise GenerationCancelled()

    def _fail(self, reason):
        self.failure = reason
        return False

    def _fingerprint(self, path):
        self.fingerprints += 1
        return stat_fingerprint(path)

    def _remember(self, key, value, size):
        if size <= self.cache_chars:
            while self.cache and self.cached_chars + size > self.cache_chars:
                _, (_, removed) = self.cache.popitem(last=False)
                self.cached_chars -= removed
            self.cache[key] = (value, size)
            self.cached_chars += size
        return value

    def _load(self, path, page):
        key = (path, page, 'source')
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key][0]
        if not path.is_file() or path.is_symlink() or path.suffix.lower() not in ('.txt', '.pdf', '.docx'):
            raise ValueError('unsupported_source')
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError('source_limit')
        before = self._fingerprint(path)
        if path in self.revisions and self.revisions[path] != before:
            raise ValueError('source_changed')
        self.extractions += 1
        blocks = _blocks(path, page)
        if len(blocks) != 1 or len(blocks[0][1]) > MAX_TEXT_CHARS:
            raise ValueError('extraction_unresolved')
        raw = blocks[0][1]
        text = canonical(raw)
        if self._fingerprint(path) != before:
            raise ValueError('source_changed')
        self.revisions[path] = before
        return self._remember(key, (raw, text), len(raw) + len(text))

    def _reconstructed(self, path, page, raw):
        # Indexing can introduce spaces at hard splits and start overlap in a
        # token. Accept only chunks the actual algorithms can reproduce, not
        # arbitrary substrings with relaxed numerical boundaries. Existing
        # databases can contain either legacy or structured chunks.
        key = (path, page, 'chunks')
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key][0]
        self._cancel()
        self.reconstructions += 1
        values = {canonical(c.text) for policy in (chunk_text, chunk_structured_text)
                  for c in policy(raw)}
        if path.suffix.lower() == '.docx':
            # DOCX heading styles are not recoverable from flattened text.
            # Use the actual indexer with no DB access, only on fallback.
            from src.pdf_indexer import FileIndexer
            self.extractions += 1
            values.update(canonical(text) for _, _, text in
                          FileIndexer(structured_chunking=True)._extract(path))
            if self._fingerprint(path) != self.revisions[path]:
                raise ValueError('source_changed')
        return self._remember(key, values, sum(map(len, values)))

    def __call__(self, ref, quote):
        self._cancel()
        try:
            item = self.passages[ref]
            index = int(ref[1:]) - 1
            if not 0 <= index < len(self.chunks):
                return self._fail('reference_unresolved')
            chunk = self.chunks[index]
            path = Path(self.resolve(chunk['source_file']))
            page = chunk.get('page_number')
            full = chunk['text']
            if (item.get('source') != path.name or item.get('page') != page
                    or item.get('chunk') != chunk.get('chunk_index')):
                return self._fail('reference_unresolved')
            if not visible_prefix(full, item['text']):
                return self._fail('visible_passage_unresolved')
            if not isinstance(quote, str) or not 8 <= len(quote) <= 1500:
                return self._fail('quote_unresolved')
            # Canonical chunk contains the locator, and the original contains
            # the full chunk. A surviving unrelated quote is insufficient.
            normalized = canonical(full)
            if not contains_tokens(normalized, canonical(quote)):
                return self._fail('quote_outside_passage')
            raw, source = self._load(path, page)
            if not contains_tokens(source, canonical(quote)):
                return self._fail('quote_original_unresolved')
            if (not contains_tokens(source, normalized)
                    and normalized not in self._reconstructed(path, page, raw)):
                return self._fail('full_passage_unresolved')
        except GenerationCancelled:
            raise
        except Exception:
            # Extractors can raise format-specific exceptions; no stale fallback.
            return self._fail('source_read_unresolved')
        self._cancel()
        return True

    def quantity_comparison_view(self, ref, *, structural=False):
        """Return a quantity-comparison view of the visible original span.

        Called after the real proof succeeded. No text beyond the transmitted
        passage can provide support. Ambiguous or reconstructed-only alignment
        yields None (no extra support); old validation remains available.
        """
        import re
        self._cancel()
        try:
            item = self.passages[ref]
            chunk = self.chunks[int(ref[1:])-1]
            path = Path(self.resolve(chunk['source_file']))
            raw, _ = self._load(path, chunk.get('page_number'))
            shown = item['text']
            if shown != chunk['text'] and shown.endswith('…'):
                shown = shown[:-1]
            # Match tokens in their actual order, not substring fragments.
            words = shown.split()
            if not words:
                return None
            pattern = r'(?<!\S)' + r'\s+'.join(map(re.escape,words)) + r'(?!\S)'
            matches = re.finditer(pattern,raw)
            first = next(matches,None)
            if first is None or next(matches,None) is not None:
                return None
            span = first[0]
            from src.rag_quantity_006 import normalize, pdf_continuations
            if path.suffix.lower() == '.pdf' and normalize(span,pdf_wrap=True) != normalize(span):
                # Text extraction does not reliably distinguish paragraph gaps
                # from line wraps. Only the comparison view may use geometry.
                import pdfplumber
                self.extractions += 1
                with pdfplumber.open(path) as doc:
                    page = doc.pages[chunk['page_number']-1]
                    lines = page.extract_text_lines(return_chars=False)
                    allowed = pdf_continuations(lines, page=page if structural else None)
                if self._fingerprint(path) != self.revisions[path]:
                    return None
                return normalize(span,pdf_wrap=True,allowed_pairs=allowed)
            return normalize(span)
        except GenerationCancelled:
            raise
        except Exception:
            return None

    def finish(self):
        self._cancel()
        try:
            for path, revision in self.revisions.items():
                if self._fingerprint(path) != revision:
                    return self._fail('source_changed')
        except Exception:
            return self._fail('source_read_unresolved')
        self._cancel()
        return True


def assess_provenance(answer, passages, chunks, resolve, *, question='', cancel_event=None, cache_chars=CACHE_CHARS, scope_policy=None, quantity_layout=False):
    """RAG-002 gate plus real proof; optional comparison-only layout policy."""
    from dataclasses import replace
    from src.rag_validation_002 import assess
    session = PassageProof(chunks, passages, resolve, cancel_event=cancel_event, cache_chars=cache_chars)
    decision = assess(answer, passages, session, question=question, scope_policy=scope_policy,
                      quantity_view=(lambda ref: session.quantity_comparison_view(ref, structural=quantity_layout == 'structural')) if quantity_layout else None)
    if decision.accepted and not session.finish():
        decision = replace(decision, reason='source_revision_unresolved', category='unresolved')
    elif decision.reason == 'original_mismatch' and session.failure:
        decision = replace(decision, reason=session.failure, category='unresolved')
    return decision, dict(extractions=session.extractions, fingerprints=session.fingerprints, reconstructions=session.reconstructions)
