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
    quality003 = getattr(engine, 'rag_quality_003', False)
    if quality003:
        engine.last_rag_quality_003 = None
        engine.last_rag_provenance_003 = None
    if getattr(engine, 'rag_quality_002', False):
        engine.last_rag_quality_002 = None
    if not chunks:
        return ABSTAIN, []
    raw = engine.build_context(chunks, question=question)
    passages = json.loads(raw)
    if not passages:
        return ABSTAIN, []
    prompt = engine.build_prompt(raw, question)
    if quality003:
        from src.rag_generation_004 import prompt_for
        prompt = prompt_for(getattr(engine, 'rag_generation_004', 'current'), raw, question, prompt)
    stream = getattr(engine.backend, 'generate_stream', None)
    text = (stream(prompt, engine.model, cancel_event=cancel_event) if stream
            else engine.backend.generate(prompt, engine.model))
    check_cancel()
    validator = validate_answer
    if getattr(engine, 'rag_quality_001', False):
        from src.rag_validation_001 import validate_answer as validator
    proof = lambda ref, quote: engine._original_proof_0233(chunks, ref, quote)
    if quality003:
        from src.rag_provenance_003 import assess_provenance
        def resolve(stored):
            if engine.source_root is None:
                raise ValueError('No authorized source root')
            return engine._resolve_source_path(stored)
        decision, diagnostics = assess_provenance(text, passages, chunks, resolve,
                                                  question=question, cancel_event=cancel_event,
                                                  scope_policy='notice' if getattr(engine, 'rag_quality_005', False) else None,
                                                  quantity_layout='structural' if getattr(engine, 'rag_quality_007', False) else getattr(engine, 'rag_quality_006', False))
        engine.last_rag_quality_003 = decision
        engine.last_rag_provenance_003 = diagnostics
        reason = decision.reason
    elif getattr(engine, 'rag_quality_002', False):
        from src.rag_validation_002 import assess
        decision = assess(text, passages, proof, question=question)
        engine.last_rag_quality_002 = decision
        reason = decision.reason
    else:
        reason = validator(text, passages, proof)
    check_cancel()
    engine.last_hybrid_0266 = reason
    if reason != 'accepted_unverified_semantics':
        return ABSTAIN, []
    # Keep positional F references consistent with the transmitted context.
    return text.strip(), chunks[:len(passages)]
