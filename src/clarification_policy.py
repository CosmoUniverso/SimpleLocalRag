"""Conservative clarification hints for ambiguous local-document searches.

A suggestion is not an assertion of relevance. Never use raw cosine as a
probability and never reveal any source name, path, text or personal detail.
The user's request remains usable without providing a clarification.
"""
from __future__ import annotations

import math

from src.adaptive_search import plan_query
from src.entity_retrieval import explicit_project_names
from src.hybrid_recall import memory_like_description


def suggest_clarification(question: str, hits: list[dict]) -> str | None:
    """Ask about source *references*, only on explicit vagueness and a close tie.

    Scores are only compared if both are primary semantic scores for the same
    query/model. This rule deliberately abstains when scores are missing or
    incomparable. Threshold is a conservative heuristic, not calibrated.
    """
    if not isinstance(question, str) or not isinstance(hits, list) or not question.strip():
        return None
    plan = plan_query(question, limit=5)
    if (not (plan.vague or memory_like_description(question)) or plan.anchored
            or explicit_project_names(question) or len(hits) < 2):
        return None
    first = hits[0]
    first_source = first.get('source_file')
    if not isinstance(first_source, str) or not first_source:
        return None
    second_index = next((i for i, hit in enumerate(hits[1:5], 1)
                         if isinstance(hit.get('source_file'), str)
                         and hit['source_file'] != first_source), None)
    if second_index is None:
        return None
    second = hits[second_index]
    # The current engine sets a primary E5 score even if rank fusion or a
    # neural reranker changes the order; do NOT compare it to secondary scores.
    if first.get('semantic_score_source', 'embedding principale') != 'embedding principale':
        return None
    if second.get('semantic_score_source', 'embedding principale') != 'embedding principale':
        return None
    a, b = first.get('semantic_score'), second.get('semantic_score')
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in (a, b)):
        return None
    if abs(float(a) - float(b)) > 0.035:
        return None
    return (f"La descrizione potrebbe riferirsi a più fonti: F1 oppure "
            f"F{second_index + 1}. Ti riferisci a una delle due, "
            "o puoi aggiungere un dettaglio per restringere la ricerca? "
            "Sono corrispondenze possibili, non fatti verificati.")
