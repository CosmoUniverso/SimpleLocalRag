"""Offline, fail-closed verbatim evidence from the ORIGINAL local document.

Never infer page/line/paragraph from a chunk alone. Re-read the source and
match quoted text against its current extracted contents. TXT lines are physical
lines; PDF lines are *extracted text* lines, not page-layout coordinates.
"""
from __future__ import annotations

import re
from pathlib import Path

_MIN_WORDS = 4
_SENTENCES = re.compile(r'(?<=[.!?])\s+|\n\s*\n')


def _blocks(path: Path, page):
    ext = path.suffix.lower()
    if ext == '.txt':
        return [(None, path.read_text(encoding='utf-8-sig'))]
    if ext == '.pdf':
        import pdfplumber
        with pdfplumber.open(path) as doc:
            if page is None or not isinstance(page, int) or not 1 <= page <= len(doc.pages):
                return []
            return [(page, doc.pages[page - 1].extract_text() or '')]
    if ext == '.docx':
        import docx
        from docx.table import Table
        doc = docx.Document(path)
        units = []
        for item in doc.iter_inner_content():
            if isinstance(item, Table):
                for row in item.rows:
                    cell_text = ' | '.join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if cell_text:
                        units.append(cell_text)
            elif item.text.strip():
                units.append(item.text.strip())
        return [(None, '\n\n'.join(units))]
    return []


def _candidates(text: str):
    # Try self-contained original sentences, not arbitrary clipped substrings.
    if 25 <= len(text.strip()) <= 450 and not re.search(r'\n\s*\n',text):
        yield text.strip()
    for block in re.split(r'\n\s*\n', text):
        for sentence in _SENTENCES.split(block):
            sentence = sentence.strip()
            if len(sentence.split()) >= _MIN_WORDS and len(sentence) <= 450:
                yield sentence


def _match_verbatim(source: str, candidate: str):
    words = re.split(r'\s+', candidate.strip())
    if not words:
        return None
    # Allow only whitespace reflow (chunker normalizes whitespace). Matching
    # remains case-sensitive and punctuation-sensitive, no fuzzy rewriting.
    pattern = r'\s+'.join(re.escape(w) for w in words)
    matches = list(re.finditer(pattern, source))
    if not matches:
        return None
    # Ambiguous occurrences must not get a falsely precise locator.
    if len(matches) != 1:
        return {'ambiguous': True}
    match = matches[0]
    return {'quote': source[match.start():match.end()], 'offset': match.start(),
            'end': match.end(), 'ambiguous': False}


def locate_quote(source_path, chunk, *, page=None, max_chars=450, query=''):
    """Return verified quote and physical/extraction locator, or None.

    Read-only, no network, no OCR. Reject unsupported files, missing sources,
    ambiguous quote matches, or sources that no longer contain the passage.
    """
    path = Path(source_path)
    if not path.is_file() or path.is_symlink() or path.suffix.lower() not in ('.txt', '.pdf', '.docx'):
        return None
    if not isinstance(chunk, str) or not chunk.strip():
        return None
    try:
        pages = _blocks(path, page)
    except Exception:
        # Extraction failure must not generate guessed citations. Do not leak paths.
        return None
    query_words = {w.lower() for w in re.findall(r'\w+', query) if len(w) > 3}
    for page_number, source in pages:
        choices = list(_candidates(chunk))
        choices.sort(key=lambda s: (-len(query_words.intersection(re.findall(r'\w+', s.lower()))), -min(len(s), 260)))
        for sentence in choices:
            evidence = _match_verbatim(source, sentence)
            if not evidence or evidence.get('ambiguous') or len(evidence['quote']) > max_chars:
                continue
            start, end = evidence['offset'], evidence['end']
            start_line = source.count('\n', 0, start) + 1
            end_line = source.count('\n', 0, end) + 1
            # Paragraph and sentence numbers refer to the extracted text.
            para = len(re.findall(r'\n\s*\n', source[:start])) + 1
            boundaries = list(re.finditer(r'\n\s*\n',source[:start]))
            block_start = boundaries[-1].end() if boundaries else 0
            sentence_start = (len(re.findall(r'(?<=[.!?])\s+', source[block_start:start])) + 1)
            sentence_end = sentence_start + len(re.findall(r'(?<=[.!?])\s+', source[start:end]))
            location = {'quote': evidence['quote'], 'page': page_number,
                        'paragraph': para, 'sentence_start': sentence_start,
                        'sentence_end': sentence_end, 'line_start': start_line,
                        'line_end': end_line, 'format': path.suffix.lower()}
            if path.suffix.lower() == '.docx':
                location['line_start'] = location['line_end'] = None
            return location
    return None


def citation_label(data):
    if not data:
        return 'posizione non verificabile'
    parts = []
    if data['page'] is not None:
        parts.append(f"pagina {data['page']}")
    if data['format'] == '.docx':
        parts.append(f"blocco testuale {data['paragraph']}")
    elif data['format'] == '.txt':
        a, b = data['line_start'], data['line_end']
        parts.append(f"righe {a}-{b}" if b != a else f"riga {a}")
        parts.append(f"paragrafo {data['paragraph']}")
    else:
        a, b = data['line_start'], data['line_end']
        parts.append(f"riga estratta {a}" if b == a else f"righe estratte {a}-{b}")
        parts.append(f"blocco {data['paragraph']}")
    start = data.get('sentence_start')
    end = data.get('sentence_end')
    if start is not None:
        parts.append(f"frasi {start}-{end}" if end != start else f"frase {start}")
    return ', '.join(parts)


def original_contains_quote(source_path, quote, *, page=None):
    """Re-open local original and check the exact proof, allowing whitespace reflow.

    Does not assert a unique locator or semantic entailment. No network/OCR.
    """
    path=Path(source_path)
    if not isinstance(quote,str) or not 8<=len(quote)<=1500 or not path.is_file() or path.is_symlink() or path.suffix.lower() not in ('.txt','.pdf','.docx'):
        return False
    try:
        words=quote.strip().split()
        if not words:return False
        pattern=r'\s+'.join(re.escape(w) for w in words)
        if words[0][0].isalnum():pattern=r'(?<!\w)'+pattern
        if words[-1][-1].isalnum():pattern+=r'(?!\w)'
        return any(re.search(pattern,text) for _,text in _blocks(path,page))
    except (OSError,ValueError,RuntimeError,ImportError):
        return False
