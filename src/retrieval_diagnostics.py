"""Privacy-preserving rerank position diagnostics. Never store document text or IDs."""
from __future__ import annotations


def empty_diagnostics() -> dict:
    return {"applied": False}


def summarize_rerank(pool: list[dict], neural: list[dict], final: list[dict],
                     *, policy: str) -> dict:
    """Report positional shifts without recording text, filenames, source IDs or scores."""
    if len(pool) < 2 or len(pool) != len(neural):
        return empty_diagnostics()
    original = [item["id"] for item in pool]
    neural_ids = [item["id"] for item in neural]
    if set(original) != set(neural_ids) or len(set(original)) != len(original):
        return empty_diagnostics()
    final_positions = {row["id"]: index for index, row in enumerate(final, 1)}
    neural_positions = {cid: index for index, cid in enumerate(neural_ids, 1)}
    demotions = sum(neural_positions[cid] - i >= 5 for i, cid in enumerate(original, 1))
    return {
        "applied": True,
        "policy": str(policy),
        "reranked": len(pool),
        "initial_top_after_neural": neural_positions[original[0]],
        "neural_top_after_policy": final_positions.get(neural_ids[0], 0),
        "large_demotions": demotions,
        "neural_top10_lost_after_policy": sum(
            final_positions.get(cid, len(final) + 1) > 10 for cid in neural_ids[:10]
        ),
    }
