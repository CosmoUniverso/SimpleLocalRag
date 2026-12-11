"""Opt-in, content-free diagnostics for bounded native streaming.

A successful process exit does not prove that the token limit was reached.
Never infer a stop reason from elapsed time or the length of stdout.
"""
from time import monotonic
import os
from contextlib import contextmanager
from contextvars import ContextVar
from src.native_output import NativeAnswerStream, NativeIncompleteAnswer, NativeOutputError, describe_native_output
from src.streaming_process import GenerationCancelled, GenerationTimedOut, GenerationProcessError


_JUDGE_STAGE_0276 = ContextVar("slr_judge_stage_0276", default=(None, None))

@contextmanager
def native_judge_stage_0276(stage, units=None):
    # Fixed vocabulary only; never record document/prompt content.
    value = (stage, units if stage == "claims" and type(units) is int and 1 <= units <= 12 else None) if stage in ("proposal", "claims") else (None, None)
    token = _JUDGE_STAGE_0276.set(value)
    try:
        yield
    finally:
        _JUDGE_STAGE_0276.reset(token)

_FINAL_ONLY = ContextVar("slr_native_final_only_0268", default=False)

@contextmanager
def native_final_only(enabled=True):
    """Scoped to the calling worker; never change a shared backend setting."""
    token = _FINAL_ONLY.set(bool(enabled) or _FINAL_ONLY.get())
    try:
        yield
    finally:
        _FINAL_ONLY.reset(token)

def run_traced_stream(backend, stream, command, *, prompt, on_delta, cancel_event,
                      timeout, env, judge=False):
    trace = getattr(backend, 'native_trace_0252', None)
    legacy_fix = os.environ.get("SLR_LEGACY_PARSER_0275", "0") == "1"
    final_only = _FINAL_ONLY.get() or legacy_fix
    cleaner = NativeAnswerStream(on_delta, prompt=prompt, final_only=final_only)
    start = monotonic()
    status = 'unknown_error'
    response = ''
    returncode = None
    parser_code = None
    try:
        response = stream(command, env=env, timeout=timeout,
                          on_delta=cleaner.feed, cancel_event=cancel_event)
        returncode = 0
        if cancel_event.is_set():
            raise GenerationCancelled()
        answer = cleaner.finish(response)
        status = 'completed'
        return answer
    except GenerationCancelled:
        status = 'cancelled'; raise
    except GenerationTimedOut:
        status = 'timeout'; raise
    except NativeIncompleteAnswer as exc:
        status = 'incomplete'
        parser_code = getattr(exc, 'parser_code', 'incomplete_answer')
        raise
    except NativeOutputError as exc:
        status = 'parser_error'
        parser_code = getattr(exc, "parser_code", "extract_failed")
        raise
    except GenerationProcessError as exc:
        returncode = exc.returncode
        status = 'process_error'; raise
    finally:
        if isinstance(trace, list):
            # Never include argv, stdout, stderr, prompt, or exception messages.
            # Only the benchmark opts in and resets the list per answer.
            try:
                budget = int(command[command.index('-n') + 1])
                ctx = int(command[command.index('-c') + 1])
                reasoning_budget = int(command[command.index("--reasoning-budget") + 1]) if "--reasoning-budget" in command else None
                metadata = describe_native_output(cleaner._raw or response, prompt=prompt)
                judge_stage, judge_units = _JUDGE_STAGE_0276.get() if judge else (None, None)
                trace.append(dict(stage='judge' if judge else 'answer', judge_stage_0276=judge_stage, judge_units_0276=judge_units, status=status,
                                  max_tokens=budget, reasoning_budget_requested=reasoning_budget,
                                  context_size=ctx, timeout_s=timeout,
                                  json_schema_requested="--json-schema" in command,
                                  elapsed_s=round(monotonic()-start,3),
                                  device=backend.last_device, returncode=returncode,
                                  final_only_0268=final_only, legacy_parser_0275=legacy_fix,
                                  parser_code_0268=parser_code, **metadata))
            except Exception:
                # Diagnostics may never change generation outcomes.
                trace.append({'status':status,'diagnostics_unavailable':True})
