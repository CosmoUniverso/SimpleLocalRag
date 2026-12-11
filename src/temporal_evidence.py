"""0250: explicit source-declared status, not a calendar or truth oracle.

Only locally declared labels at the beginning of a headed passage are used.
No inferred dates, filename ordering, mtime, or cross-section propagation.
"""
from dataclasses import dataclass
import re
from collections import defaultdict
from src.audit_retrieval import chunk_heading, heading_lines, content_terms
from src.streaming_process import GenerationCancelled

_LABEL = re.compile(r'^\s*(?:(?:verbale|documento|nota)\s+storic[oa]\s*:\s*)?(?:(?:stato|status)\s*:\s*)?(?P<label>(?:disposizione|procedura|regola|versione|norma)\s+(?:vigente|in vigore|revocata|abrogata|superata|non pi[uù] in vigore)|(?:current|superseded|revoked)\s+(?:policy|procedure|version))(?P<extra>\s*,\s*non applicabile oggi)?\s*[.:;\n]\s*', re.I)
_OLD = re.compile(r'\b(?:revocata|abrogata|superata|non pi[uù]|superseded|revoked)\b',re.I)
_OTHER = re.compile(r'\b(?:disposizione|procedura|regola|versione|norma)\s+(?:vigente|in vigore|revocata|abrogata|superata|non pi[uù] in vigore)\b|\b(?:current|superseded|revoked)\s+(?:policy|procedure|version)\b',re.I)
_HISTORY = re.compile(r'\b(?:in passato|nel passato|un tempo|in precedenza|all.epoca|storic\w*|precedent\w*|revocat\w*|abrogat\w*|superat\w*|prima della (?:modifica|revisione|revoca)|vecchi\w*|originari\w*|era|erano|fosse|fossero|aveva|avevano|previous\w*|historical|formerly|old version|before the (?:change|revision)|used to)\b',re.I)
_CURRENT = re.compile(r'\b(?:oggi|attualmente|adesso|vigente|in vigore|corrente|attual\w*|currently|current|now|in force)\b',re.I)
_COMPARISON = re.compile(r'\b(?:confront\w*|differenz\w*|cambiament\w*|cambiat\w*|modificat\w*|prima e dopo|evoluzion\w*|rispetto a|compar\w*|versus)\b',re.I)

@dataclass(frozen=True)
class DeclaredStatus:
    status: str
    heading: str
    quote: str
    start: int
    end: int
    body: str


def intent(query):
    """Explicit temporal intent only; ambiguous/date/quoted queries are preserved."""
    if re.search(r'\d|["«»“”]|\b(?:domani|futur\w*|prossim\w*|tomorrow|future|next year)\b',query,re.I): return 'anchored'
    past=bool(_HISTORY.search(query)); current=bool(_CURRENT.search(query))
    if _COMPARISON.search(query) or (past and current): return 'comparison'
    return 'historical' if past else 'current' if current else 'unspecified'


def declared_status(text):
    heading=chunk_heading(text)
    if not heading or len(heading_lines(text))!=1: return None
    offset=text.find('\n')+1
    if not offset: return None
    m=_LABEL.match(text[offset:])
    if not m: return None
    body=text[offset+m.end():]
    # Mixed status declarations in one chunk are not resolved automatically.
    if not body.strip() or _OTHER.search(body): return None
    status='obsolete' if _OLD.search(m['label']) else 'current'
    if status=='current' and (m['extra'] or re.search(r'\b(?:non applicabile oggi|non pi[uù] in vigore|cessa di avere efficacia)\b',body,re.I)): return None
    start=offset+m.start('label'); end=offset+m.end('extra') if m['extra'] else offset+m.end('label')
    return DeclaredStatus(status,heading,text[start:end],start,end,body)


def _check(cancel_event):
    if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()


def _sentences(body,normalize):
    return [set(normalize(s)) for s in re.split(r'[.!?;\n]+',body) if s.strip()]


def prefer_current(query,hits,normalize,*,cancel_event=None):
    """Exclude only explicitly obsolete alternatives with a unique, already
    eligible current counterpart. Both must have the same explicit heading,
    distinct sources and strongly overlapping query-relevant sentences.
    The heuristic does not establish entailment or legal validity. Discovery,
    historical/comparison/anchored requests, and ambiguous pairs are unchanged.
    Never split an evidence bundle. All input dicts and original texts survive.
    """
    _check(cancel_event)
    if intent(query) not in ('current','unspecified'): return hits,[]
    groups=defaultdict(list)
    terms=content_terms(query,normalize)
    if not terms: return hits,[]
    for i,h in enumerate(hits):
        if i%64==0: _check(cancel_event)
        status=declared_status(h['text'])
        if status:
            # Exact explicit heading, not filename; generic bare headings are excluded.
            scope=' '.join(status.heading.casefold().split())
            heading_terms=set(normalize(status.heading))-set(normalize('capitolo sezione appendice chapter section'))
            heading_terms={t for t in heading_terms if not any(c.isdigit() for c in t)}
            if len(heading_terms)>=2:
                groups[scope].append((h,status,_sentences(status.body,normalize),terms-heading_terms))
    excluded=set()
    for group in groups.values():
        _check(cancel_event)
        current=[x for x in group if x[1].status=='current']
        if len(current)!=1: continue  # do not adjudicate competing current sources
        new,_,new_sentences,_=current[0]
        if new.get('evidence_bundle'): continue
        for old,status,old_sentences,topic in group:
            if status.status!='obsolete' or old.get('evidence_bundle') or old['source_file']==new['source_file']: continue
            relevant=[s for s in old_sentences if s & topic]
            if not relevant: continue
            def same_topic(a,b):
                common=a&b
                return len(common)>=3 and bool(common&topic) and len(common)/max(1,len(a|b))>=.4
            if all(any(same_topic(a,b) for b in new_sentences) for a in relevant):
                excluded.add(old['id'])
    _check(cancel_event)
    return ([h for h in hits if h['id'] not in excluded],[h['id'] for h in hits if h['id'] in excluded]) if excluded else (hits,[])
