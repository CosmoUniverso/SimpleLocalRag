"""Convert llama.cpp/Prism console output to answer-only text.

CLI stdout is NOT an answer API: it can contain echoed private prompts, banners,
reasoning and performance lines.  Never forward arbitrary stdout to a GUI.
We stream only after a recognizable end-of-reasoning delimiter; otherwise
extraction is done at process completion. Ambiguous console transcripts fail
closed rather than leaking the original prompt into the conversation.
"""
from __future__ import annotations

import re

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))")
_END_THOUGHT = re.compile(r"\[End thinking\]|</think>", re.IGNORECASE)
_START_THOUGHT = re.compile(r"\[Start thinking\]|<think>", re.IGNORECASE)
_STATS = re.compile(r"(?im)^\s*\[\s*Prompt:\s*\d+(?:\.\d+)?\s*t/s\b.*$")
_EXIT = re.compile(r"(?im)^\s*Exiting\.\.\.\s*$")
_PROMPT_ECHO = re.compile(r"(?m)^>\s+")
_NATIVE_SIGNS = re.compile(
    r"(?im)^(?:Loading model|build\s*:|model\s*:|ftype\s*:|modalities\s*:|available commands:|\s*/exit or Ctrl\+C|\s*/regen|\s*/clear)"
)


class NativeOutputError(RuntimeError):
    """Console output cannot be safely separated from a prompt echo."""


class NativeIncompleteAnswer(NativeOutputError):
    """Reasoning started but no final-answer boundary was produced."""


# Narrow leading metacognitive continuations observed after a native end marker.
# Not a language detector, nor a guarantee that arbitrary unmarked thinking is absent.
_META_LEADING = re.compile(r"^\s*[\"'“”]*\s*maybe\s+(?:the\s+user\s+)?expects\s+(?:an?\s+)?answer\s*:", re.I)


def reject_unmarked_reasoning(answer):
    if _META_LEADING.search(answer):
        raise NativeIncompleteAnswer("Continuazione metacognitiva non marcata dopo il ragionamento")


# Narrow observed 0267 metacognitive prefix. Do not infer language or strip
# arbitrary text: a quote or a legitimate sentence about translation survives.
_META_0268 = re.compile(r'^\s*["“]*\s*devo rispondere in italiano usando solo i dati\s*[.!:]?', re.I)


def reject_protocol_reasoning_0268(answer):
    if _META_0268.search(answer):
        exc = NativeIncompleteAnswer("Continuazione metacognitiva non marcata dopo il ragionamento")
        exc.parser_code = 'unmarked_reasoning_0268'
        raise exc


def _normalized(raw: str) -> str:
    return _ANSI.sub("", raw).replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def _trim_native_trailer(text: str) -> str:
    positions = [match.start() for marker in (_STATS, _EXIT)
                 if (match := marker.search(text))]
    if positions:
        text = text[:min(positions)]
    return text.strip()


def _answer_after_known_echo(text: str, prompt: str) -> str | None:
    """Handle non-reasoning models only when the echoed prompt is identifiable.

    Never guess from blank lines or a generic console banner. The echo must
    match the user-supplied prompt prefix and have a recognizable end marker.
    """
    first_line = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
    if len(first_line) < 12:
        return None
    prefix = first_line[:min(24, len(first_line))]
    for marker in _PROMPT_ECHO.finditer(text):
        after = text[marker.end():]
        if not after.startswith(prefix):
            continue
        # The native fork sometimes echoes multiline prompts verbatim.
        if after.startswith(prompt):
            return _trim_native_trailer(after[len(prompt):])
        # For long prompts its console truncation has a literal suffix.
        truncated = re.search(r"\.\.\.\s*\(truncated\)", after[:8192], re.IGNORECASE)
        if truncated:
            return _trim_native_trailer(after[truncated.end():])
    return None


def _remove_verified_prompt_echo(text: str, prompt: str) -> str:
    """Remove a CLI-echoed prompt *before* inspecting thought delimiters.

    Index contents are untrusted and can themselves contain [Start thinking]
    and [End thinking]. Such markers in the echoed prompt must never be used
    to mark the beginning of model output.
    """
    echoes = list(_PROMPT_ECHO.finditer(text))
    if not echoes:
        # Unmarked exact echo could also contain forged delimiters. Refuse it
        # rather than trusting the markers to distinguish prompt from answer.
        if prompt and len(prompt) >= 12 and prompt in text:
            raise NativeOutputError("Prompt nativo ripetuto senza delimitatore verificabile")
        return text
    first_line = next((line.strip() for line in prompt.splitlines() if line.strip()), "")
    for marker in echoes:
        after = text[marker.end():]
        if after.startswith(prompt):
            return after[len(prompt):].lstrip()
        if len(first_line) >= 12 and after.startswith(first_line[:min(24, len(first_line))]):
            # Prism versions emit either "... (truncated)" or "(truncated)".
            # A literal marker inside the private prompt is ambiguous: refuse.
            if "(truncated)" in prompt.casefold():
                raise NativeOutputError("Prompt e marcatori di troncamento ambigui")
            truncated = re.search(r"(?:\.{3}\s*)?\(truncated\)\s*(?:\n|$)",
                                  after[:8192], re.IGNORECASE)
            if truncated:
                return after[truncated.end():].lstrip()
    raise NativeOutputError("Echo del prompt non verificabile; output bloccato per privacy")


def describe_native_output(raw: str, *, prompt: str = "") -> dict:
    """Content-free observations, not a claimed native stop reason."""
    text = _normalized(str(raw))
    result = {"stdout_chars": len(text), "echo_verified": None,
              "thinking_started": None, "thinking_ended": None,
              "final_chars": None, "stats_seen": None,
              "exit_seen": None, "stop_reason": "unknown"}
    try:
        text = _remove_verified_prompt_echo(text, str(prompt))
    except NativeOutputError:
        result["echo_verified"] = False
        return result
    result["echo_verified"] = True if _PROMPT_ECHO.search(_normalized(str(raw))) else None
    result["stats_seen"] = bool(_STATS.search(text))
    result["exit_seen"] = bool(_EXIT.search(text))
    start = list(_START_THOUGHT.finditer(text))
    end = list(_END_THOUGHT.finditer(text))
    result["thinking_started"] = bool(start)
    result["thinking_ended"] = bool(start and end and end[-1].start() > start[-1].end())
    try:
        result["final_chars"] = len(extract_native_answer(raw, prompt=prompt))
    except NativeOutputError:
        pass
    return result


def extract_native_answer(raw: str, *, prompt: str = "") -> str:
    """Extract the user-facing answer, never return echoed input or thinking.

    An explicit end-of-thinking marker is trusted only if a start marker
    precedes it; this avoids interpreting an isolated quoted closing marker as
    proof that the remaining text is a final answer.
    """
    text = _normalized(str(raw))
    # A native prompt echo is hostile input. Remove it before parsing markers.
    text = _remove_verified_prompt_echo(text, str(prompt))
    end_match = None
    for candidate in _END_THOUGHT.finditer(text):
        before = text[:candidate.start()]
        if _START_THOUGHT.search(before):
            end_match = candidate
    if end_match:
        if _START_THOUGHT.search(text, end_match.end()):
            raise NativeIncompleteAnswer("Nuovo ragionamento senza delimitatore finale")
        answer = _trim_native_trailer(text[end_match.end():])
        if not answer:
            raise NativeIncompleteAnswer("Ragionamento terminato senza risposta finale")
    elif _START_THOUGHT.search(text):
        # Incomplete reasoning is never a final user-facing answer.
        raise NativeIncompleteAnswer("Il runtime non ha completato la risposta finale del modello")
    elif _NATIVE_SIGNS.search(text) or _PROMPT_ECHO.search(text):
        # Non-reasoning model: parse only when the actual prompt echo can be
        # delimited reliably. Otherwise fail closed instead of leaking input.
        answer = _answer_after_known_echo(text, str(prompt))
        if not answer:
            raise NativeOutputError(
                "Il runtime ha prodotto output da console non separabile in modo sicuro "
                "dalla risposta. Prova un runtime con output strutturato."
            )
    else:
        answer = _trim_native_trailer(text)
    if prompt and answer == prompt.strip():
        raise NativeOutputError("Il runtime ha ripetuto soltanto il prompt")
    if not answer:
        raise NativeOutputError("Il runtime non ha prodotto una risposta finale utilizzabile")
    reject_unmarked_reasoning(answer)
    return answer


class NativeAnswerStream:
    """Incremental privacy-first output adapter.

    A small suffix is held so terminal statistics split across chunks are
    never forwarded. Models without explicit thought delimiters are delivered
    at completion (not raw-streamed): correctness/privacy over latency.
    """
    def __init__(self, callback, *, prompt="", suffix_hold=96, final_only=False):
        self._callback = callback
        self.prompt = str(prompt)
        self._raw = ""
        self._emitted = ""
        self._suffix_hold = suffix_hold
        self._final_only = final_only

    def feed(self, fragment: str):
        self._raw += str(fragment)
        if len(self._raw) > 16 * 1024 * 1024:
            raise NativeOutputError("Output nativo troppo esteso: parsing interrotto")
        if self._final_only:
            return
        # Document text may contain forged native thought delimiters. When it
        # does, defer all rendering until the echoed prompt is stripped safely
        # during finish(). No intermediate frame may reveal that document text.
        if (_START_THOUGHT.search(self.prompt) or _END_THOUGHT.search(self.prompt)
                or "(truncated)" in self.prompt.casefold()):
            return
        text = _normalized(self._raw)
        end = None
        for candidate in _END_THOUGHT.finditer(text):
            if _START_THOUGHT.search(text[:candidate.start()]):
                end = candidate
        if end is None or _START_THOUGHT.search(text, end.end()):
            return
        suffix = text[end.end():]
        tail = _trim_native_trailer(suffix) if (_STATS.search(suffix) or _EXIT.search(suffix)) else suffix.lstrip()
        # Do not publish a partial suspicious prefix even with a small suffix_hold.
        # Valid sentences beginning with "maybe" are deferred to finish(), not rejected.
        leading = tail.lstrip(" \t\n\r\"'“”").casefold()
        first = leading.split(maxsplit=1)[0] if leading else ""
        if "maybe".startswith(first) or first == "maybe":
            return
        if tail.startswith(self._emitted):
            count = max(len(self._emitted), len(tail) - self._suffix_hold)
            next_text = tail[len(self._emitted):count]
            if next_text:
                self._emitted += next_text
                self._callback(next_text)

    def finish(self, raw_fallback: str = "") -> str:
        raw = self._raw if self._raw else raw_fallback
        answer = extract_native_answer(raw, prompt=self.prompt)
        if self._final_only:
            reject_protocol_reasoning_0268(answer)
        if self._emitted and not answer.startswith(self._emitted):
            exc = NativeOutputError("Incoerenza nell'output progressivo del runtime")
            exc.parser_code = "stream_prefix_mismatch"
            raise exc
        rest = answer[len(self._emitted):]
        if rest:
            self._callback(rest)
            self._emitted += rest
        return answer
