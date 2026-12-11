"""Conservative local intent analysis for approximate project references.

No aliases, facts or generated query expansions. A non-identity question must
never be answered by merely finding a similar name.
"""
from dataclasses import dataclass
import re
from src.entity_retrieval import query_guesses
from src.audit_retrieval import content_terms

# Only an explicitly marked quoted span may extend a guessed name. Do not
# treat arbitrary quoted content elsewhere in a question as an entity.
_QUOTED_NAME = re.compile(r'\b(?:tipo|forse|come|chiam\w*|denomin\w*)\s+["«“]([^"»”\n]{2,100})["»”]', re.I)
_DETAIL = re.compile(r'\b(?:chi|perch[eé]|quando|dove|quanto|quanta|quanti|quante|come\s+(?:funziona|si|[a-z]+va))\b', re.I)
_REQUEST_WORDS = 'sto stavo cercando cercare cerco cerca cercami trovare trovami trovarmelo trovarlo riesci riuscire possibile potresti puoi tipo forse ricordare ricordo ricordi simile somiglia nome chiamato denominato intitolato progetto progetti esiste presente conoscere conosci identificare identifica indicami mostra mostrami quale quali cosa chi come nome scheda documento documenti fonte fonti citare'

@dataclass(frozen=True)
class ProjectIntent:
    guesses: tuple[str, ...]
    attributes: frozenset[str]
    detail: bool


def project_intent(query, normalize, fillers, *, filter_deictic=False):
    quoted = [m.group(1).strip() for m in _QUOTED_NAME.finditer(query)
              if re.fullmatch(r"[\wÀ-ÿ'-]+(?:[ \t]+[\wÀ-ÿ'-]+){0,2}", m.group(1).strip())]
    # The legacy extractor misses a leading quote. Preserve its other guesses.
    guesses = tuple(dict.fromkeys(quoted + query_guesses(query)))[:6]
    if filter_deictic:
        from src.retrieval_calibration import DEICTIC
        guesses = tuple(g for g in guesses if g in quoted or g.casefold() not in DEICTIC)
    name_terms = {word for guess in guesses for word in normalize(guess)}
    # Remove marked name spans before extract_meaning: its quote preference
    # otherwise discards the factual part of a question with a quoted name.
    stripped = _QUOTED_NAME.sub(' ', query) if quoted else query
    attributes = frozenset(content_terms(stripped, normalize) - name_terms - set(fillers)
                           - set(normalize(_REQUEST_WORDS)))
    if filter_deictic:
        attributes = attributes - set(normalize(" ".join(DEICTIC)))
    # Distinguish "come si chiama" from a factual question. A factual
    # interrogative alone signals detail even if no attribute token survives.
    detail_question = bool(_DETAIL.search(stripped)) and not bool(re.search(r'\bcome\s+si\s+chiam\w*\b', stripped, re.I))
    # Identity requests can include 'nome', but that must not mask another
    # factual clause or a remaining attribute.
    detail = bool(attributes or detail_question)
    return ProjectIntent(guesses, attributes, detail)
