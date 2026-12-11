"""Retrieval-stage candidate preservation and bounded deterministic reranking.

Cross-encoder scores are uncalibrated ordering signals, not evidence that a
question has an answer. Dense recall is explicitly protected in the *candidate
pool*, not misleadingly claimed to be protected in the final top-k results.
"""
from __future__ import annotations

import math


def select_candidate_pool(fused_hits: list[dict], dense_ids: list[int], *,
                          budget: int = 48, dense_quota: int = 24,
                          alternate_ids=None, alternate_quota: int = 0,
                          lexical_ids=None, lexical_quota: int = 0) -> list[dict]:
    """Include the dense head and add fused candidates, deduplicated by chunk ID.

    Dense reserves prevent fusion from starving a neural reranker of the
    strongest candidates from independently trained embedding models. Keep
    original hit objects, no mutation or invented sources. Remaining slots
    favor fused ordering.
    """
    if (not 1 <= budget <= 256 or not 0 <= dense_quota <= budget or
            not 0 <= alternate_quota <= budget or not 0 <= lexical_quota <= budget or
            dense_quota + alternate_quota + lexical_quota > budget):
        raise ValueError('Budget candidati non valido')
    by_id = {hit['id']: hit for hit in fused_hits}
    # Preserve independent embedding heads: RRF can otherwise displace unique
    # BGE-M3 candidates even though both models searched the full corpus.
    reserve = [cid for cid in dense_ids if cid in by_id][:dense_quota]
    selected = set(reserve)
    other = [cid for cid in (alternate_ids or []) if cid in by_id and cid not in selected]
    selected.update(other[:alternate_quota])
    lexical = [cid for cid in (lexical_ids or []) if cid in by_id and cid not in selected]
    selected.update(lexical[:lexical_quota])
    for hit in fused_hits:
        if len(selected) >= budget:
            break
        selected.add(hit['id'])
    # Preserve RRF order within chosen pool; includes all reserved dense IDs.
    return [dict(hit) for hit in fused_hits if hit['id'] in selected][:budget]


def rerank_with_scores(question: str, hits: list[dict], scorer,
                       *, max_candidates: int = 48, cancel_event=None) -> list[dict]:
    """Cross-encoder inference on bounded source text, fail before reordering.

    The result includes every supplied hit; only the prefix is reranked. Bad
    scores or scorer failures raise to let caller preserve original ranking.
    """
    if not 1 <= max_candidates <= 256:
        raise ValueError('Numero candidati reranker non valido')
    head = hits[:max_candidates]
    if len(head) < 2:
        return [dict(hit) for hit in hits]
    texts = [' '.join(str(hit.get('text', '')).split())[:1800] for hit in head]
    scores = scorer.score_pairs(str(question), texts, cancel_event=cancel_event)
    if len(scores) != len(head):
        raise ValueError('Reranker: numero punteggi incoerente')
    numbers = [float(value) for value in scores]
    if not all(math.isfinite(value) for value in numbers):
        raise ValueError('Reranker: punteggi non finiti')
    # Stable equal-score ordering, with opaque raw relevance score. No sigmoid
    # or mapping to percent: it would misrepresent ranking as confidence.
    indices = sorted(range(len(head)), key=lambda idx: (-numbers[idx], idx))
    reordered = []
    for idx in indices:
        hit = dict(head[idx])
        hit['cross_encoder_score'] = numbers[idx]
        reordered.append(hit)
    return reordered + [dict(hit) for hit in hits[max_candidates:]]


def preserve_secondary_head(ranked_hits: list[dict], secondary_ids: list[int], *,
                            valid_ids: set[int] | None = None) -> tuple[list[dict], bool]:
    """Promote the secondary encoder's top admissible hit without losing sources.

    Intentionally separate from neural scoring. The top hit of an independently
    trained model is a ranking *prior*, not a verified fact or calibrated score.
    Keep the original hit objects and all remaining ranks unchanged.
    """
    if not ranked_hits or not secondary_ids:
        return list(ranked_hits), False
    present = {hit['id']: i for i, hit in enumerate(ranked_hits)}
    # Only the actual top secondary hit, never a lower one if top is excluded
    # by an exact-number anchor, may be protected.
    wanted = secondary_ids[0]
    if (wanted not in present or
            valid_ids is not None and wanted not in valid_ids):
        return list(ranked_hits), False
    idx = present[wanted]
    return [ranked_hits[idx]] + ranked_hits[:idx] + ranked_hits[idx+1:], True


def blend_independent_rankings(ranked_hits: list[dict],
                               secondary_ids: list[int],
                               primary_ids: list[int], *,
                               neural_weight: float = 1.0,
                               secondary_weight: float = 0.75,
                               primary_weight: float = 0.35,
                               rrf_k: int = 60) -> list[dict]:
    """Experimental rank-level blending, limited to the cross-encoder pool.

    Cross-encoder ranks and two *independent* embedding ranks are combined
    through reciprocal rank fusion; cosine and raw logits are never mixed.
    The cross-encoder is the default if no secondary model is available.
    This does NOT estimate relevance probability, correctness or answerability.
    The caller passes the cross-encoder-ranked head followed by the untouched
    tail and invokes this only for the head selected for neural inference.
    """
    if not ranked_hits or not secondary_ids:
        return [dict(hit) for hit in ranked_hits]
    if rrf_k <= 0 or any(not math.isfinite(w) or w < 0 for w in
                        (neural_weight, secondary_weight, primary_weight)):
        raise ValueError('Parametri fusione ranking non validi')
    secondary_rank = {cid: pos for pos, cid in enumerate(secondary_ids, 1)}
    primary_rank = {cid: pos for pos, cid in enumerate(primary_ids, 1)}
    scored = []
    for neural_rank, hit in enumerate(ranked_hits, 1):
        cid = hit['id']
        score = neural_weight / (rrf_k + neural_rank)
        m3_rank = secondary_rank.get(cid)
        e5_rank = primary_rank.get(cid)
        if m3_rank is not None:
            score += secondary_weight / (rrf_k + m3_rank)
        if e5_rank is not None:
            score += primary_weight / (rrf_k + e5_rank)
        updated = dict(hit)
        updated['ensemble_rank_score'] = score
        updated['ensemble_neural_rank'] = neural_rank
        if m3_rank is not None:
            updated['ensemble_m3_rank'] = m3_rank
        if e5_rank is not None:
            updated['ensemble_e5_rank'] = e5_rank
        scored.append((score, neural_rank, updated))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item[2] for item in scored]
