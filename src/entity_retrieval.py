"""Conservative, offline retrieval of named projects from indexed evidence.

Only project names actually occurring in the document text / file name are
eligible. Similarity is used for *suggestions*, never to assert an identity.
No model, network request, or external dictionary is required.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

_WORD = r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ0-9'-]{1,47}"
_PROJECT = re.compile(
    rf"\bprogett[oi]\s+(?:(?:di\s+)?nome\s+|(?:denominat[oi]|chiamat[oi]|intitolat[oi])\s+)?[\"'«]?({_WORD})",
    re.IGNORECASE,
)
_LABEL = re.compile(rf"\b(?:nome\s+del\s+progetto|titolo\s+del\s+progetto|progetto|project)\s*[:=–-]\s*[\"'«]?({_WORD})", re.IGNORECASE)
_FILENAME = re.compile(rf"(?:^|[_\-\s])progett[oi][_\-\s]+({_WORD})(?:[_\-\s.]|$)", re.IGNORECASE)
_APPROXIMATE = re.compile(
    r"\b(?:nome|chiam\w*|denomin\w*|tipo|forse|somigl\w*|ricord\w*|trov\w*|cerc\w*)\b",
    re.IGNORECASE,
)
_QUESTION_PROJECT = re.compile(r"\bprogett[oi]\b", re.IGNORECASE)
_GUESSES = re.compile(
    rf"\b(?:tipo|forse|come|chiam\w*|denomin\w*)\s+({_WORD})(?:\s+(?:o|oppure)\s+({_WORD}))?",
    re.IGNORECASE,
)
_IGNORE = frozenset({
    "che", "con", "come", "questo", "questa", "quello", "di", "il", "la", "lo", "un", "una",
    "nome", "tipo", "della", "del", "dal", "dei", "al", "alla", "su", "per", "nuovo", "test",
    "demo", "dimostrativo", "sintetico", "e", "o", "oppure", "progetto", "progetti",
    "usa", "utilizza", "prevede", "comprende", "include", "contiene", "riguarda", "funziona",
    "deve", "risulta", "ha", "si", "con", "a", "ad", "in", "del", "dello", "della",
})
# Small, unambiguous Italian synonym group; does not assert that any project
# called 'Alba' is the same as a project called 'Aurora'.
_RELATED = (frozenset({"alba", "aurora"}),)


def canonical(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def names_in_chunk(text: str, source_file: str) -> set[str]:
    names = set()
    # Limit pathological input and never infer project names from arbitrary nouns.
    for match in list(_PROJECT.finditer(text[:20000]))[:100] + list(_LABEL.finditer(text[:20000]))[:100]:
        name = match.group(1).strip("-'")
        if canonical(name) not in _IGNORE and (match.re is _LABEL or name[0].isupper()):
            names.add(name)
    found = _FILENAME.search(Path(source_file).stem)
    if found and canonical(found.group(1)) not in _IGNORE:
        names.add(found.group(1))
    return names


def approximate_project_query(query: str) -> bool:
    return bool(_QUESTION_PROJECT.search(query) and _APPROXIMATE.search(query))


def query_guesses(query: str) -> list[str]:
    result = []
    for match in _GUESSES.finditer(query):
        for word in match.groups():
            if word and canonical(word) not in _IGNORE:
                result.append(word)
    # Ignore vague project requests without an actual guessed name.
    return list(dict.fromkeys(result))[:6]


def explicit_project_names(query: str) -> list[str]:
    """Names explicitly attributed to projects, rather than nearby nouns.

    Unlike fuzzy name lookup this is a *hard* constraint: when someone asks
    about ``progetto Orchidea``, generic mentions of ``progetto`` elsewhere
    are not evidence about Orchidea.  The patterns intentionally do not
    infer names from ordinary capitalised words or free-form questions.
    """
    names = []
    for pattern in (_PROJECT, _LABEL):
        for match in pattern.finditer(query[:4000]):
            raw = match.group(1)
            name = raw.strip("-'\"»“”")
            if canonical(name) in _IGNORE:
                continue
            # The bare pattern ``progetto <word>`` is grammatically
            # ambiguous: ``Quale progetto studiava ...?`` is a question,
            # NOT an explicit reference to a project named "studiava".
            # Only hard-filter when naming is explicit (capitalized name,
            # quoting, a naming verb or an attribute label like
            # ``progetto: nome``). Lowercase project names remain available
            # via the explicit-marker/quoted forms.
            prefix = query[match.start():match.start(1)]
            explicitly_named = (pattern is _LABEL or raw[:1].isupper() or
                bool(re.search(r'\b(?:chiamat[oi]|denominat[oi]|intitolat[oi]|nome)\b',
                               prefix, flags=re.IGNORECASE)) or
                bool(re.search(r'[\"\'«“]\s*$', prefix)))
            if explicitly_named:
                names.append(name)
    return list(dict.fromkeys(names))[:6]

# Corpus-grounded multi-token names: consecutive title-case words after a
# naming marker, up to three words. Not a general NER model.
_CAPITAL_TAIL = re.compile(r"(?:[ \t]+([A-ZÀ-ÖØ-Þ][A-Za-zÀ-ÖØ-öø-ÿ0-9'-]{1,47})){1,2}")
_PROJECT_EXT = re.compile(rf"\b(?:progett[oi]|fascicol[oi]|project)\s+(?:(?:denominat[oi]|chiamat[oi]|intitolat[oi])\s+)?[\"'«]?({_WORD})", re.I)


def _extend_name(text, match):
    first=match.group(1).strip("-'")
    tail=_CAPITAL_TAIL.match(text,match.end(1)) if first[:1].isupper() else None
    return first + (' '+tail.group(0).strip() if tail else '')


def full_names_in_chunk(text,source_file):
    text=text[:20000]; names=set()
    for pattern in (_PROJECT_EXT,_LABEL):
        for match in list(pattern.finditer(text))[:100]:
            first=match.group(1).strip("-'")
            if canonical(first) not in _IGNORE and (pattern is _LABEL or first[:1].isupper()):
                names.add(_extend_name(text,match))
    if not names:
        names=names_in_chunk(text,source_file)
    return names


def full_explicit_names(query):
    legacy=explicit_project_names(query); keys={canonical(n) for n in legacy}; names=[]
    for pattern in (_PROJECT,_LABEL):
        for match in pattern.finditer(query[:4000]):
            if canonical(match.group(1).strip("-'")) in keys:
                names.append(_extend_name(query,match))
    return list(dict.fromkeys(names or legacy))[:6]


def similarity(guess: str, name: str, *, legacy=True) -> tuple[float, str]:
    a, b = canonical(guess), canonical(name)
    if a == b:
        return 1.0, "esatto"
    if legacy and any({a, b} <= group for group in _RELATED):
        return 0.87, "nome collegato"
    if not legacy and min(len(a), len(b)) >= 4:
        def phonetic(word):
            word = re.sub(r"(?:ph|f)", "f", word)
            word = re.sub(r"(?:ck|ch|k)", "k", word)
            word = re.sub(r"(?:qu|cu)", "kw", word)
            word = re.sub(r"(.)\1+", r"\1", word)
            return word
        if phonetic(a) == phonetic(b):
            return 0.89, "nome foneticamente simile"
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 2:
        return 0.0, ""
    ratio = SequenceMatcher(None, a, b).ratio()
    # A strong edit similarity; moderate resemblance should not cause spurious hits.
    if ratio >= 0.78:
        return min(0.94, ratio), "nome simile"
    return 0.0, ""


@dataclass(frozen=True)
class ProjectMatch:
    name: str
    chunk_index: int
    score: float
    reason: str


class ProjectNameIndex:
    def __init__(self, chunks: list[dict], *, generalized=False, strict_sections=False):
        self.generalized = generalized
        self.strict_sections = strict_sections
        self.names_by_index = {}
        self.entries: dict[str, tuple[str, list[int]]] = {}
        self.names_by_source: dict[str, set[str]] = {}
        self.positions_by_source: dict[str, list[int]] = {}
        for index, chunk in enumerate(chunks):
            self.positions_by_source.setdefault(str(chunk["source_file"]), []).append(index)
            names = (full_names_in_chunk if generalized else names_in_chunk)(chunk['text'],chunk['source_file'])
            self.names_by_index[index] = {canonical(n) for n in names}
            for name in sorted(names):
                key = canonical(name)
                self.names_by_source.setdefault(str(chunk["source_file"]), set()).add(key)
                if key not in self.entries:
                    self.entries[key] = (name, [])
                self.entries[key][1].append(index)

    def query_names(self, query):
        if not self.generalized: return explicit_project_names(query)
        explicit=full_explicit_names(query)
        if explicit: return explicit
        # Exact multi-word known names may be referenced without the word
        # "project". Do not force single common nouns into a project scope.
        text=query[:4000]; words=list(re.finditer(_WORD,text)); found=[]
        for i in range(len(words)):
            for n in (3,2):
                if i+n>len(words): continue
                part=words[i:i+n]
                if not all(text[a.end():b.start()].isspace() for a,b in zip(part,part[1:])): continue
                name=' '.join(m.group() for m in part); entry=self.entries.get(canonical(name))
                if entry and not any(canonical(name) in canonical(existing) for existing in found):
                    found.append(entry[0])
        return found[:6]

    def scoped_chunk_indices(self, names: list[str], chunks: list[dict]) -> set[int] | None:
        """Return only chunks grounded in every explicitly requested name.

        ``None`` means this isn't a named-project query.  An empty set means
        at least one requested project isn't present in the indexed evidence.
        For a source containing several named projects, include only matching
        sections and their immediately adjacent chunks, never the whole file.
        """
        if not names:
            return None
        keys = {canonical(name) for name in names}
        if not keys.issubset(self.entries):
            return set()
        by_source: dict[str, set[int]] = {}
        for key in keys:
            for idx in self.entries[key][1]:
                by_source.setdefault(str(chunks[idx]["source_file"]), set()).add(idx)
        if self.strict_sections:
            return self._section_scope(keys, chunks, by_source)
        allowed = set()
        for source, anchors in by_source.items():
            names_in_source = self.names_by_source.get(source, set())
            if len(names_in_source) == 1:
                allowed.update(self.positions_by_source.get(source, ()))
                continue
            for idx in self.positions_by_source.get(source, ()):
                chunk = chunks[idx]
                if idx in anchors:
                    allowed.add(idx)
                    continue
                if self.generalized and self.names_by_index.get(idx) and not (self.names_by_index[idx] & keys):
                    continue
                if self.generalized:
                    # Only unlabelled neighbors whose nearest named anchors
                    # are all within the requested scope are admitted.
                    same_page=[j for j in self.positions_by_source[source] if self.names_by_index.get(j) and chunks[j].get('page_number')==chunk.get('page_number') and isinstance(chunks[j].get('chunk_index'),int) and isinstance(chunk.get('chunk_index'),int)]
                    if same_page:
                        distances=[(abs(chunks[j]['chunk_index']-chunk['chunk_index']),j) for j in same_page]
                        distance=min(d for d,_ in distances)
                        if any(not self.names_by_index[j] <= keys for d,j in distances if d==distance): continue
                for anchor in anchors:
                    a = chunks[anchor]
                    if (chunk.get("page_number") == a.get("page_number") and
                        isinstance(chunk.get("chunk_index"), int) and
                        isinstance(a.get("chunk_index"), int) and
                        abs(chunk["chunk_index"] - a["chunk_index"]) <= 1):
                        allowed.add(idx)
                        break
        return allowed

    def _section_scope(self, keys, chunks, by_source):
        """Prefer explicit structural ownership; never admit mixed named chunks.

        Whole-source fallback remains for single-project unlabelled documents.
        In multi-project files, an unlabelled chunk needs a named heading or
        agreement of both neighboring anchors; ambiguity is not evidence.
        """
        from src.audit_retrieval import chunk_heading, heading_lines
        allowed = set()
        for source in by_source:
            positions = sorted(self.positions_by_source[source], key=lambda i: (
                chunks[i].get('page_number') or 0, chunks[i].get('chunk_index') or 0, i))
            # A single unstructured chunk can mention an identifier and its
            # human-readable name. Without structural boundaries we cannot
            # separate the text safely; retain baseline candidate behavior.
            if len(positions)==1 and len(heading_lines(chunks[positions[0]]['text']))<=1:
                allowed.update(positions)
                continue
            if self.names_by_source[source] <= keys:
                allowed.update(positions)
                continue
            owners = [self.names_by_index.get(i, set()) for i in positions]
            right = [set() for _ in positions]
            nearest = set()
            for n in range(len(positions)-1, -1, -1):
                right[n] = nearest
                if owners[n]: nearest = owners[n]
            left = set(); heading_owner = set()
            for n,i in enumerate(positions):
                text = chunks[i]['text']; names = owners[n]
                markers = heading_lines(text)
                if markers:
                    # Only an explicitly named first heading establishes ownership.
                    marker = chunk_heading(text)
                    heading_owner = ({canonical(v) for v in full_names_in_chunk(marker, '')}
                                     if marker and len(markers)==1 else set())
                    left = set()
                if names:
                    if names <= keys and (not markers or (chunk_heading(text) and len(markers)==1)): allowed.add(i)
                    # A competing named passage invalidates inherited ownership.
                    if heading_owner and not names <= heading_owner: heading_owner=set()
                    left = names
                elif heading_owner and heading_owner <= keys:
                    allowed.add(i)
                elif not markers and left and right[n] and (left | right[n]) <= keys:
                    allowed.add(i)
        return allowed

    def match(self, query: str, *, limit: int = 3, legacy=True, guesses=None) -> list[ProjectMatch]:
        if not approximate_project_query(query):
            return []
        guesses = query_guesses(query) if guesses is None else guesses
        if not guesses:
            return []
        matches = []
        for name, positions in self.entries.values():
            score, reason = max((similarity(guess, name, legacy=legacy) for guess in guesses), default=(0, ""))
            if score >= 0.78 and positions:
                matches.append(ProjectMatch(name, positions[0], score, reason))
        matches.sort(key=lambda m: (-m.score, canonical(m.name)))
        return matches[:max(1, limit)]

# Explicit role/label extraction for additional entity types. Generic text is
# never interpreted as a name merely because it begins with a capital letter.
_ENTITY = re.compile(rf'\b(?:responsabile|referente|autore|fornitore|cliente|azienda|organizzazione|sistema|prodotto|server|dispositivo)\s*[:=–-]\s*["«]?({_WORD}(?:\s+{_WORD}){{0,2}})', re.I)


def labeled_entities(text):
    return {m.group(1).strip() for m in _ENTITY.finditer(text[:20000]) if canonical(m.group(1)) not in _IGNORE}


def semantic_name_matches(entries, guesses, backend, *, limit=3, cap=128, cancel_event=None):
    """Bounded name-only embedding experiment; reject ambiguous scores.

    Returned matches are hypotheses, not identity evidence. No guessed name
    is persisted, and no arbitrary corpus truncation is performed.
    """
    from src.vector_store import cosine_similarity
    from src.streaming_process import GenerationCancelled
    import math
    if not entries or len(entries)>cap or not guesses: return []
    names=list(entries.values()); model_id=backend.identity
    queries=[]
    for g in guesses[:6]:
        if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
        queries.append(backend.embed_query(g))
    scores=[]
    for start in range(0,len(names),16):
        if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
        batch=names[start:start+16]
        vectors=backend.embed_documents([name for name,_ in batch])
        if len(vectors)!=len(batch) or backend.identity!=model_id: raise ValueError('Inconsistent entity embedding')
        for (name, positions),vec in zip(batch,vectors):
            if not positions or not vec or not all(math.isfinite(v) for v in vec): continue
            score=max((cosine_similarity(q,vec) for q in queries if len(q)==len(vec) and all(math.isfinite(v) for v in q)),default=0.)
            if math.isfinite(score) and score>=.80: scores.append((score,name,positions[0]))
    if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
    scores.sort(key=lambda x:(-x[0],canonical(x[1])))
    # Too many near-identical scores are non-discriminative.
    if len(scores)>limit and scores[0][0]-scores[limit][0]<.02: return []
    return [ProjectMatch(name,idx,min(.94,score),'nome semanticamente simile') for score,name,idx in scores[:limit]]


class SemanticNameCache:
    """Bounded exact name search, volatile and tied to one index generation.

    Never truncates a corpus to arbitrary first names. A cancelled/failed build
    is not published. Compact double arrays avoid Python-float object overhead.
    """
    def __init__(self, *, cap=4096, max_values=4_194_304):
        self.cap=cap
        self.max_values=max_values
        self._cache=None

    def match(self, entries, guesses, backend, *, limit=3, cancel_event=None):
        from array import array
        from math import isfinite
        from src.vector_store import cosine_similarity
        from src.streaming_process import GenerationCancelled
        def check():
            if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
            if backend.identity!=model_id: raise ValueError('Modello semantico cambiato')
        if not entries or not guesses: return []
        if len(entries)>self.cap:
            raise ValueError('Limite memoria nomi superato')
        model_id=backend.identity
        names=tuple((name,positions[0]) for name,positions in entries.values() if positions)
        check()
        key=(model_id,names)
        if self._cache is not None and self._cache[0]!=key: self._cache=None
        queries=[]
        for g in guesses[:6]:
            check(); v=backend.embed_query(g); check()
            if not len(v) or not all(isfinite(x) for x in v): raise ValueError('Query embedding non valido')
            queries.append(array('d',v))
        dim=len(queries[0])
        if any(len(q)!=dim for q in queries) or dim*len(names)>self.max_values:
            raise ValueError('Dimensione o budget memoria nomi non valido')
        if self._cache is None:
            vectors=[]
            for start in range(0,len(names),16):
                check(); batch=names[start:start+16]
                result=backend.embed_documents([name for name,_ in batch]); check()
                if len(result)!=len(batch): raise ValueError('Numero embedding nomi non valido')
                for vec in result:
                    if len(vec)!=dim or not all(isfinite(x) for x in vec): raise ValueError('Embedding nome non valido')
                    vectors.append(array('d',vec))
            check(); self._cache=(key,dim,vectors)
        _,cached_dim,vectors=self._cache
        if cached_dim!=dim:
            self._cache=None
            raise ValueError('Dimensione modello cambiata')
        scores=[]
        for i,((name,idx),vec) in enumerate(zip(names,vectors)):
            if i%16==0: check()
            score=max(cosine_similarity(q,vec) for q in queries)
            if isfinite(score) and score>=.80: scores.append((score,name,idx))
        check(); scores.sort(key=lambda x:(-x[0],canonical(x[1])))
        if len(scores)>limit and scores[0][0]-scores[limit][0]<.02: return []
        return [ProjectMatch(name,idx,min(.94,score),'nome semanticamente simile') for score,name,idx in scores[:limit]]
