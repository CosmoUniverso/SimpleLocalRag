"""Opt-in single-generation RC route: exact B policy, no second LLM judge.
Checks source identity, citation syntax and quantities, NOT full entailment.
Never emit the unchecked answer to the UI or relax a failed verification.
"""
import json
from src.consolidated_generation_0268 import validate_answer
from src.evidence_verifier import ABSTAIN
from src.streaming_process import GenerationCancelled


def answer(engine, question, chunks, *, cancel_event=None):
    def check_cancel():
        if cancel_event is not None and cancel_event.is_set():
            raise GenerationCancelled()
    check_cancel()
    engine.last_hybrid_0266 = 'empty_context'
    if not chunks:
        return ABSTAIN, []
    raw = engine.build_context(chunks, question=question)
    passages = json.loads(raw)
    if not passages:
        return ABSTAIN, []
    prompt = engine.build_prompt(raw, question)
    stream = getattr(engine.backend, 'generate_stream', None)
    text = (stream(prompt, engine.model, cancel_event=cancel_event) if stream
            else engine.backend.generate(prompt, engine.model))
    check_cancel()
    reason = validate_answer(text, passages,
        lambda ref, quote: engine._original_proof_0233(chunks, ref, quote))
    check_cancel()
    engine.last_hybrid_0266 = reason
    if reason != 'accepted_unverified_semantics':
        return ABSTAIN, []
    # Keep positional F references consistent with the transmitted context.
    return text.strip(), chunks[:len(passages)]
