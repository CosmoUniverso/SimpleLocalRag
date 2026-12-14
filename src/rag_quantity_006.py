"""Comparison-only whitespace handling for explicit quantities.

Horizontal Unicode spaces are distinct from line/paragraph separators. A single
PDF line wrap is allowed only for a complete measurement at a sentence end,
with prose before the number. This is a conservative layout heuristic, not a
semantic or PDF table parser. Never join separate paragraphs or source refs.
"""
import re
from collections import Counter
from src.time_quantity_0268 import _PATTERN as TIME
from src.evidence_verifier import _QUANTITY as MEASURE
from src.rag_validation_001 import _PERCENT as PERCENT, _POINTS as POINTS

# Unicode Zs plus tab, explicitly excluding vertical whitespace and zero-width
# formatting characters. Do not normalize the document or unrelated text.
H = r'[\t \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]'
SOFT = H + r'*\r?\n' + H + '*'
_PATTERNS = (TIME, MEASURE, PERCENT, POINTS)
_HORIZONTAL = tuple(re.compile(p.pattern.replace(r'[ \t]', H), p.flags) for p in _PATTERNS)
# Only the number/unit gap may be a line wrap, never "per / cento" or
# "punti / percentuali". Unit must end the sentence or the visible passage.
_WRAPPED = tuple(re.compile(p.pattern.replace(r'[ \t]+', '(?:'+H+'+|'+SOFT+')',1)
                            .replace(r'[ \t]*', '(?:'+H+'*|'+SOFT+')',1)
                            + r'(?='+H+r'*(?:[.!?,;)]|$))', p.flags) for p in _PATTERNS)
_H_RE = re.compile(H+'+')
_BREAK = re.compile(SOFT)


def pdf_continuations(lines, *, page=None):
    """Unique adjacent line pairs consistent with a wrapped prose line.

    PDF text extraction may collapse paragraph/column boundaries to a single
    newline. Require plausible vertical leading, aligned left margins and a
    substantial preceding prose line. This is intentionally conservative and
    does not establish semantic association or reliable table structure.
    """
    pairs = Counter((a['text'].strip(),b['text'].strip()) for a,b in zip(lines,lines[1:]))
    allowed = set()
    structure = None
    for i,(a,b) in enumerate(zip(lines,lines[1:])):
        pair = (a['text'].strip(),b['text'].strip())
        try:
            h1 = a['bottom']-a['top']; h2 = b['bottom']-b['top']
            # A normal wrap ends near the local text column's right edge.
            # Without another comparable body line, keep the break unresolved.
            right_edge = any(c is not a and c is not b
                             and abs(c['x0']-a['x0']) <= 0.6*h1
                             and abs((c['bottom']-c['top'])-h1) <= 0.25*h1
                             and abs(c['x1']-a['x1']) <= 2*h1
                             and c['x1']-c['x0'] >= 8*h1
                             and abs(c['top']-a['top']) <= 8*h1
                             for c in lines[max(0,i-8):i+10])
            if (right_edge and pairs[pair] == 1 and min(h1,h2) > 0 and
                    max(h1,h2) <= 1.25*min(h1,h2) and
                    0.85*h1 <= b['top']-a['top'] <= 1.6*max(h1,h2) and
                    abs(a['x0']-b['x0']) <= 0.6*max(h1,h2) and
                    a['x1']-a['x0'] >= 8*h1 and
                    len(re.findall(r'[^\W\d_]+',pair[0])) >= 4):
                if page is not None and structure is None:
                    structure = (tuple(page.edges), {tuple(cell) for table in page.find_tables() for cell in table.cells})
                if structure is None or same_pdf_region(a, b, *structure):
                    allowed.add(pair)
        except (KeyError,TypeError):
            continue
    return allowed


def same_pdf_region(a, b, edges, cells):
    """Veto inferred wraps across explicit PDF drawing/cell boundaries.

    Coordinates use pdfplumber's top-origin system. A common cell is allowed;
    ambiguous or partial cell membership is not. Rules outside the bridge,
    including outer borders, do not split the two lines. No semantic inference.
    """
    def box(obj):
        return (obj['x0'], obj['top'], obj['x1'], obj['bottom'])
    def intersects(x, y):
        return min(x[2], y[2]) > max(x[0], y[0]) and min(x[3], y[3]) > max(x[1], y[1])
    def contains(outer, inner):
        return all((outer[0] <= inner[0], outer[1] <= inner[1],
                    outer[2] >= inner[2], outer[3] >= inner[3]))
    first, second = box(a), box(b)
    touched = {cell for cell in cells if intersects(cell, first) or intersects(cell, second)}
    if touched and (len(touched) != 1 or not all(contains(next(iter(touched)), line)
                                                for line in (first, second))):
        return False
    # The swept strip between the two baselines uses their common x extent.
    # Detect graphic boundaries even where the table finder cannot form cells.
    left, right = max(first[0], second[0]), min(first[2], second[2])
    top, bottom = (first[1]+first[3])/2, (second[1]+second[3])/2
    if left >= right or top >= bottom:
        return False
    for edge in edges:
        x0, y0, x1, y1 = box(edge)
        if edge.get('orientation') == 'h' and top < (y0+y1)/2 < bottom and max(left,x0) < min(right,x1):
            return False
        # Any vertical separator intersecting a line's interior makes region
        # membership ambiguous, even if extraction merged neighboring cells.
        if edge.get('orientation') == 'v':
            x = (x0+x1)/2
            if any(line[0] < x < line[2] and max(y0,line[1]) < min(y1,line[3])
                   for line in (first, second)):
                return False
    return True


def normalize(text, *, pdf_wrap=False, allowed_pairs=None):
    """Normalize only within recognized measurements, never arbitrary whitespace."""
    def horizontal(m):
        return _H_RE.sub(' ',m[0])
    def wrapped(m):
        if '\n' not in m[0]:
            return m[0]
        # Do not connect standalone values, headings, lists or table entries.
        prefix = text[text.rfind('\n',0,m.start())+1:m.start()].strip()
        if (len(re.findall(r'[^\W\d_]+',prefix)) < 2 or
                re.search(r'[:|;.!?]\s*$',prefix) or '|' in prefix):
            return m[0]
        if allowed_pairs is not None:
            start = text.rfind('\n',0,m.start())+1
            end = text.find('\n',m.end())
            pair = tuple(t.strip() for t in text[start:end if end >= 0 else len(text)].splitlines())
            if pair not in allowed_pairs:
                return m[0]
        return _BREAK.sub(' ',m[0])
    if pdf_wrap:
        for pattern in _WRAPPED:
            # Rebind text every iteration: match offsets refer to this string.
            text = pattern.sub(wrapped,text)
    for pattern in _HORIZONTAL:
        text = pattern.sub(horizontal,text)
    return text
