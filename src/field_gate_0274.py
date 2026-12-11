"""Conservative lexical admission for explicit subject + quoted field requests.

Not entailment. No value extraction for generation, no corpus-specific aliases.
Only a single unambiguous heading and a populated explicit field in the same
original passage can add lexical admission; no cross-source term union.
"""
import re
from src.audit_retrieval import chunk_heading, heading_lines
from src.temporal_evidence import declared_status
from src.adaptive_search import respects_numeric_anchors

_REQUEST = re.compile(r'^\s*(?:quale\s+valore\s+riporta|che\s+valore\s+riporta|qual\s+[èe]\s+il\s+valore\s+riportato\s+da)\s+(?P<subject>[\wÀ-ÿ][\wÀ-ÿ .\-]{0,90}?)\s+per\s+(?:la\s+voce|il\s+campo|il\s+parametro|l[’\']attributo|la\s+colonna)\s*["“«](?P<field>[^"“”«»\r\n]{2,100})["”»]\s*\?\s*$', re.I)
_UNAVAILABLE = re.compile(r'^(?:non\s+(?:disponibile|definito|definita|indicato|indicata|specificato|specificata|applicabile|registrato|registrata)|da\s+(?:definire|stabilire|compilare)|n\s*/\s*d|n\s*/\s*a|sconosciut[oa]|nessun\s+dato|\?+|[-–—]+)\b|^(?:\?+|[-–—]+)$', re.I)
_AMBIGUOUS = re.compile(r'\b(?:revocat[oa]|abrogat[oa]|superat[oa]|non\s+applicabile\s+oggi|non\s+pi[uù]\s+in\s+vigore)\b',re.I)


def _fold(text):
    return ' '.join(text.casefold().split())


def explicit_field_support(query, hits):
    m = _REQUEST.fullmatch(query)
    if not m:
        return False
    subject, field = map(_fold, (m['subject'],m['field']))
    if not subject or not field or re.search(r'\b(?:e|oppure|o|confronto|contro)\b',subject):
        return False
    label = re.compile(r'^\s*'+re.escape(field)+r'\s*(?:[:=|])\s*(?P<value>.+?)\s*$',re.I)
    phrased = re.compile(r'^\s*per la voce '+re.escape(field)+r'\s*,\s*il valore (?:registrato|riportato)\s+(?:[èe]|[èe]\s+pari\s+a)\s+(?P<value>.+?)\s*$',re.I)
    values=set()
    for hit in hits:
        text=hit['text']
        heading=chunk_heading(text)
        if not heading or len(heading_lines(text))!=1 or not respects_numeric_anchors(query,text):
            continue
        # An exact subject at the end of a marked heading, not a substring
        # such as Altair in Altairbis or a reference in unrelated prose.
        if not re.search(r'(?<![\w-])'+re.escape(subject)+r'$',_fold(heading)):
            continue
        status=declared_status(text)
        if (status and status.status!='current') or _AMBIGUOUS.search(text):
            continue
        for line in text.splitlines()[1:]:
            match=label.fullmatch(_fold(line)) or phrased.fullmatch(_fold(line))
            if match:
                value=match['value'].strip(' .;')
                if value and not _UNAVAILABLE.search(value):
                    values.add(value)
    # Competing values are not automatically adjudicated here.
    return len(values)==1
