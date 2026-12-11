"""Conservative retrieval-only interpretation of quoted attributes and reported values.

The original question remains in prompts, source checks and answer validation.
No alias, corpus metadata, gold passage or generated rewrite is used. Ambiguous
requests, actual quotations and numeric constraints are not rewritten.
"""
import re

_QUOTED = re.compile(r'["“«]([^"“”«»\r\n]{2,160})["”»]')
_FIELD = re.compile(r'\b(?:voce|campo|parametro|attributo|colonna|indicazione|proprietà|proprieta)\s*[:=]?\s*$', re.I)
_EXACT = re.compile(r'\b(?:frase esatta|testo identico|parole esatte|letteralmente|citazione esatta|cerca la frase|contiene la frase)\b', re.I)
_REPORTED = re.compile(
    r'(?P<subject>(?:per|riguardo a|in merito a)\s+[^.!?;\r\n]{1,120}?)\s*,?\s+'
    r'(?:ho (?:trovato|letto|visto)\s+(?:anche\s+)?(?:il\s+)?valore|era riportato\s+(?:il\s+)?valore)\s+'
    r'(?P<reported>[^!?;\r\n]{1,100}?)\.\s*'
    r'(?P<current>(?:oggi|attualmente|adesso)\s+[^?!;\r\n]{2,300}\?)', re.I)
_COMPARE = re.compile(r'\b(?:confront\w*|differenz\w*|rispetto a|precedent\w*|revocat\w*|vecchi\w*|era|erano|prima|dopo|storico|storica|cambi\w*)\b', re.I)


def retrieval_query(query):
    """Return a conservative search interpretation; never change input text."""
    if not isinstance(query, str) or not query.strip() or _EXACT.search(query):
        return query
    q = query.strip()
    m = _REPORTED.fullmatch(q)
    if m and not _COMPARE.search(m['current']) and not _QUOTED.search(m['reported']):
        # Only a single, explicitly reported contextual value. Do not drop
        # constraints in a second clause, range, or embedded factual question.
        reported = m['reported']
        if re.fullmatch(r'[\w\s.,:/%°+\-]{1,100}', reported) and not re.search(r'\b(?:e|oppure|o|tra|fra|ma|se|quando|dove|che|per|con|senza|circa|almeno|massimo|minimo)\b', reported, re.I):
            return f"{m['subject']}, {m['current']}"
    quotes = list(_QUOTED.finditer(q))
    if len(quotes) == 1 and q.endswith('?') and _FIELD.search(q[:quotes[0].start()]):
        m = quotes[0]
        # Only remove the attribute's quotation delimiters; all other words
        # (especially entity identifiers and numbers) are preserved.
        return q[:m.start()] + m.group(1) + q[m.end():]
    return query
