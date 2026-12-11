"""Fail-closed validation of LLM quotation marks and source IDs.

Model-generated assertions are NOT certified by this: only literal quotations
and cited source identifiers are checked, then the UI separately displays
reopened-source excerpts with location.
"""
import re
from src.evidence_locator import locate_quote

_MODEL_QUOTES = re.compile(r'«([^»]{20,450})»|“([^”]{20,450})”|"([^"\n]{20,450})"')
_CITES = re.compile(r'\[F(\d{1,6})\]')


def sanitize_answer_quotes(message, chunks, resolver):
    allowed = {i for i in range(1,len(chunks)+1)}
    def fix_ref(match):
        return match.group(0) if int(match.group(1)) in allowed else '[fonte non verificata]'
    cleaned = _CITES.sub(fix_ref, str(message))

    def fix_quote(match):
        fragment = next((part for part in match.groups() if part is not None),'')
        if len(fragment.split()) < 4:
            return match.group(0)
        for chunk in chunks:
            try:
                # Quote must be contained in the indexed chunk AND in the
                # *current original source*, not merely a plausible paraphrase.
                if fragment not in chunk.get('text',''):
                    continue
                original = locate_quote(resolver(chunk['source_file']), fragment,
                                        page=chunk.get('page_number'))
                if original and fragment in original['quote']:
                    return match.group(0)
            except (OSError, ValueError):
                continue
        return '[citazione letterale non verificata nell’originale]'
    return _MODEL_QUOTES.sub(fix_quote,cleaned)
