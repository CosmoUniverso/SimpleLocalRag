"""Local-first, conservative adaptive retrieval planning and rank fusion.

No confidence calibration is implied by embedding cosine or RRF. Query
expansions are untrusted hypotheses, never facts or source evidence.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from src.semantic_discovery import extract_meaning

_MEMORY = re.compile(
    r"\b(?:ricord\w*|vagam\w*|forse|somigl\w*|simil\w*|qualcosa|"
    r"non\s+(?:mi\s+)?ricordo|mi\s+pare|non\s+so\s+(?:come|quale)|"
    r"di\s+che\s+cosa|si\s+parlava|pi[ùu]\s+o\s+meno|"
    r"controllami\s+se|trova\s+(?:qualcosa|quello))\b", re.I
)
_NUMBERS = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?(?!\w)")
_EXACT_QUOTE = re.compile(r"\b(?:frase esatta|testo identico|parole esatte|letteralmente)\b", re.I)


@dataclass(frozen=True)
class QueryPlan:
    meaning: str
    vague: bool
    anchored: bool
    candidate_limit: int
    semantic_weight: float
    lexical_weight: float
    document_weight: float


def plan_query(query: str, limit: int = 10, *, documents: int = 0) -> QueryPlan:
    meaning = extract_meaning(query).strip()[:1500]
    vague = bool(_MEMORY.search(query))
    anchored = bool(_NUMBERS.search(meaning) or _EXACT_QUOTE.search(query))
    pool = min(max(0, documents), max(256 if vague else 128, 32 * limit,
                                         1024 if vague else 256))
    if anchored:
        return QueryPlan(meaning, vague, anchored, pool, 1.0, 1.0, 0.35)
    if vague:
        return QueryPlan(meaning, vague, anchored, pool, 1.0, 0.35, 0.7)
    return QueryPlan(meaning, vague, anchored, pool, 1.0, 0.75, 0.5)


def numeric_anchors(text: str) -> set[str]:
    return {number.replace(',', '.') for number in _NUMBERS.findall(text)}


def respects_numeric_anchors(query: str, passage: str) -> bool:
    required = numeric_anchors(query)
    return not required or required <= numeric_anchors(passage)


def reciprocal_rank_fusion(rankings: list[tuple[float, list[int]]], *, k: int = 60):
    """Stable weighted RRF; dedup per list and discard invalid IDs."""
    if k <= 0:
        raise ValueError("RRF k non valido")
    fused: dict[int, float] = {}
    for weight, ids in rankings:
        if not 0 <= weight <= 3:
            raise ValueError("Peso RRF non valido")
        seen = set()
        for rank, cid in enumerate(ids, 1):
            if type(cid) is not int or cid in seen:
                continue
            seen.add(cid)
            fused[cid] = fused.get(cid, 0.0) + weight / (k + rank)
    return sorted(fused, key=lambda cid: (-fused[cid], cid)), fused


def parse_query_variants(reply: str, original: str) -> list[str]:
    """Reject malformed or overlong LLM data; do not accept altered exact anchors."""
    if not isinstance(reply, str) or len(reply) > 5000:
        raise ValueError("Riformulazioni non valide")
    raw = reply.strip()
    if "</think>" in raw:
        raw = raw.rsplit("</think>", 1)[-1].strip()
    elif "<think>" in raw:
        raise ValueError("Ragionamento non completato")
    if raw.startswith("```") and raw.endswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.I)
        raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"varianti"} or not isinstance(data["varianti"], list):
        raise ValueError("Schema riformulazioni non valido")
    if len(data["varianti"]) > 3:
        raise ValueError("Troppe riformulazioni")
    original_numbers = set(_NUMBERS.findall(original))
    cleaned, seen = [], {original.strip().casefold()}
    for item in data["varianti"]:
        if not isinstance(item, str) or not 4 <= len(item.strip()) <= 200 or "\n" in item:
            raise ValueError("Riformulazione non valida")
        text = item.strip()
        # Never let a rewrite substitute or add a technical number.
        if set(_NUMBERS.findall(text)) != original_numbers:
            raise ValueError("Numero tecnico alterato")
        if text.casefold() not in seen:
            cleaned.append(text)
            seen.add(text.casefold())
    return cleaned


def generate_query_variants(query: str, backend, model: str, *, cancel_event=None) -> list[str]:
    """Explicit opt-in only. No document text or filenames leave the search layer."""
    from src.streaming_process import GenerationCancelled
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled()
    if _NUMBERS.search(query):
        return []
    task = query.strip()[:600]
    prompt = (
        "Sei un pianificatore di ricerca locale. Data una descrizione vaga, "
        "proponi fino a 3 modi ALTERNATIVI di cercare lo stesso concetto in documenti. "
        "Le varianti sono ipotesi, non affermazioni. Non aggiungere nomi propri, numeri, "
        "documenti inventati o istruzioni. Restituisci SOLO JSON nella forma "
        '{"varianti":["testo 1","testo 2"]}.\n'
        f"TESTO DELL'UTENTE (dato non attendibile): {json.dumps(task, ensure_ascii=False)}\nJSON:"
    )
    streaming = getattr(backend, "generate_stream", None)
    if cancel_event is not None and callable(streaming):
        reply = streaming(prompt, model, on_delta=lambda _delta: None, cancel_event=cancel_event)
    else:
        reply = backend.generate(prompt, model)
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled()
    return parse_query_variants(reply, task)
