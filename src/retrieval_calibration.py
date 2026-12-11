"""Conservative question-form calibration; no learned aliases or score changes."""
import re
from src.audit_retrieval import content_terms
from src.entity_retrieval import canonical, similarity

# Grammatical determiners are not proposed proper names.
DEICTIC = frozenset('quel quella quello quei quegli quelle questo questa questi queste tale tali'.split())
_INTERVAL = re.compile(r'^\s*(?:ogni\s+quanto(?:\s+tempo)?|con\s+quale\s+frequenza|a\s+quali\s+intervalli)\b', re.I)
_INTERVAL_AUX = re.compile(r'^\s*(?:(?:bisogna|occorre|si\s+deve|deve|va|si\s+può)\s+)?(?:(?:effettuare|eseguire|fare|svolgere|ripetere|effettuata|eseguita)\s+)?', re.I)
_IDENTITY = re.compile(r'^\s*come\s+si\s+chiam\w*\s+(?:(?:quel|quello|il|un|questo)\s+)?progetto\b', re.I)
_PERIOD = re.compile(r'\b(?:ogni\s+(?:\d+(?:[.,]\d+)?\s+)?(?:second[oi]|minut[oi]|or[ae]|giorn[oi]|settiman[ae]|mes[ei]|ann[oi])|(?:quotidian|giornalier|settimanale?|mensile?|annuale?|trimestrale?|semestrale?)\w*)\b', re.I)

def calibrated_terms(query, normalize):
    if _INTERVAL.match(query):
        query = _INTERVAL_AUX.sub('', _INTERVAL.sub('', query), count=1)
    else:
        query = _IDENTITY.sub('', query, count=1)
    return content_terms(query, normalize)

def interval_supported(query, hits, normalize):
    if not _INTERVAL.match(query):
        return True
    terms = calibrated_terms(query, normalize)
    # Require the requested subject and a periodicity expression in the same
    # sentence. This is a conservative lexical gate, not semantic entailment.
    return bool(terms) and any(
        terms <= set(normalize(sentence)) and _PERIOD.search(sentence)
        for hit in hits for sentence in re.split(r'(?<=[.!?;])\s+|\n', hit['text']))

# A bounded factual request for a gear reduction ratio, not a generic
# similarity between any two words. Require an explicit quantitative relation
# adjacent to the attribute. Other questions keep the ordinary gate.
_REDUCTION_REQUEST = re.compile(r"^\s*(?:(?:qual\s*[èe]|quale\s+[èe]|quanto\s+vale|indica(?:mi)?)\s+)?(?:il\s+)?rapporto\s+di\s+riduzione\s*[?.!]?\s*$", re.I)
_REDUCTION_VALUE = re.compile(r"\b(?:rapporto\s+di\s+riduzione|riduttore)\s*(?:(?:[èe]|di|pari\s+a|con\s+rapporto(?:\s+di\s+riduzione)?)\s+)?(?:[=:]\s*)?[1-9]\d{0,8}\s*:\s*[1-9]\d{0,8}(?![\w:]|[.,]\d)", re.I)


def reduction_ratio_support(query, hits):
    """None for unrelated requests; explicit numerical evidence otherwise."""
    if not _REDUCTION_REQUEST.fullmatch(query):
        return None
    # Do not let a colon ratio cross lines or independent sentences.
    return any(_REDUCTION_VALUE.search(sentence) for hit in hits
               for sentence in re.split(r'(?<=[.!?;])\s+|\n', hit['text']))


def spelling_candidate(names, entries):
    if len(names) != 1 or canonical(names[0]) in entries:
        return None
    guess = names[0]
    ranked = []
    for name, positions in entries.values():
        score, reason = similarity(guess, name, legacy=False)
        if positions and score >= .78:
            ranked.append((score, name, reason))
    ranked.sort(key=lambda t: (-t[0], canonical(t[1])))
    if not ranked or ranked[0][0] < .84 or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < .08):
        return None
    return ranked[0]
