import re
from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    text: str
    chunk_index: int


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_hard(text: str, limit: int):
    """Split an overlong unit at whitespace when possible, never exceeding ``limit``."""
    text = text.strip()
    while len(text) > limit:
        cut = text.rfind(" ", 0, limit + 1)
        # A huge token/URL still needs deterministic hard splitting.
        if cut < max(1, limit // 3):
            cut = limit
        part = text[:cut].strip()
        if part:
            yield part
        text = text[cut:].strip()
    if text:
        yield text


def chunk_text(text: str, target_chars: int = 1800, overlap_chars: int = 300):
    """Deterministic paragraph/sentence-aware chunking with a hard character cap."""
    if target_chars < 200:
        raise ValueError("target_chars must be >= 200")
    if overlap_chars < 0 or overlap_chars >= target_chars:
        raise ValueError("overlap_chars must be >= 0 and < target_chars")

    text = _normalize_whitespace(text)
    if not text:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units = []
    for paragraph in paragraphs:
        if len(paragraph) <= target_chars:
            units.append(paragraph)
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", paragraph) if s.strip()]
        for sentence in sentences or [paragraph]:
            units.extend(_split_hard(sentence, target_chars))

    chunks = []
    current = ""
    for unit in units:
        if not current:
            current = unit
            continue
        candidate = current + "\n\n" + unit
        if len(candidate) <= target_chars:
            current = candidate
            continue

        chunks.append(current.strip())
        tail = current[-overlap_chars:].strip() if overlap_chars else ""
        overlapped = (tail + "\n\n" + unit).strip() if tail else unit
        # Preserve overlap only when it does not violate the hard cap.
        current = overlapped if len(overlapped) <= target_chars else unit

    if current:
        chunks.append(current.strip())

    return [TextChunk(value, i) for i, value in enumerate(chunks, 1) if value]


def chunk_structured_blocks(blocks, target_chars=1800, overlap_chars=300):
    """Chunk literal blocks (text, is_heading), never overlap across a heading.

    Headings are original text, not fabricated prefixes. The caller supplies
    structure from the source; no inferred PDF typography is used.
    """
    if target_chars < 200 or not 0 <= overlap_chars < target_chars:
        raise ValueError('Parametri chunk non validi')
    result = []
    parts = []
    def flush():
        if parts:
            for chunk in chunk_text('\n\n'.join(parts), target_chars, overlap_chars):
                result.append(TextChunk(chunk.text, len(result)+1))
            parts.clear()
    for text, heading in blocks:
        text = _normalize_whitespace(text)
        if not text:
            continue
        if heading:
            flush()
        parts.append(text)
    flush()
    return result


def chunk_structured_text(text, target_chars=1800, overlap_chars=300):
    """Recognize explicit standalone heading lines in TXT or extracted PDF."""
    from src.audit_retrieval import chunk_heading
    blocks = []
    pending = []
    for line in _normalize_whitespace(text).splitlines():
        if chunk_heading(line):
            if pending:
                blocks.append(('\n'.join(pending), False))
                pending.clear()
            blocks.append((line, True))
        else:
            pending.append(line)
    if pending:
        blocks.append(('\n'.join(pending), False))
    return chunk_structured_blocks(blocks, target_chars, overlap_chars)
