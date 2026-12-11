from __future__ import annotations

import ipaddress
import re

_EMAIL_RE = re.compile(r"(?<![\w.+-])[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}(?![\w-])", re.IGNORECASE)
_CF_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{6}\d{2}[A-EHLMPRST]\d{2}[A-Z]\d{3}[A-Z](?![A-Z0-9])", re.IGNORECASE)
_IBAN_RE = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){11,30}(?![A-Z0-9])", re.IGNORECASE)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+39[ .-]?)?(?:(?:3\d{2})|(?:0\d{1,3}))[ .-]?\d{3,4}[ .-]?\d{3,4}(?!\d)"
)
_CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_SECRET_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}(?![A-Za-z0-9])"),
    re.compile(r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}(?![A-Za-z0-9])", re.IGNORECASE),
    re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}(?![A-Z0-9])"),
    re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?![A-Za-z0-9_-])"),
)
_WINDOWS_PATH_RE = re.compile(r'(?<![A-Za-z0-9])(?:"[A-Za-z]:\\[^"\r\n]+"|[A-Za-z]:\\[^\s\r\n<>|"?*]+|\\\\[^\s\r\n<>|"?*]+)')
_POSIX_PATH_RE = re.compile(r"(?<![A-Za-z0-9])/(?:home|Users|mnt|tmp|var|opt|srv|root)/[^\s\r\n<>]+")


def _luhn_valid(candidate: str) -> bool:
    digits = [int(ch) for ch in candidate if ch.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for idx, digit in enumerate(digits):
        value = digit
        if idx % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        checksum += value
    return checksum % 10 == 0


def _iban_valid(candidate: str) -> bool:
    compact = "".join(ch for ch in candidate.upper() if ch.isalnum())
    if not compact.isascii() or not (15 <= len(compact) <= 34):
        return False
    if not (compact[:2].isalpha() and compact[2:4].isdigit()):
        return False
    remainder = 0
    for ch in compact[4:] + compact[:4]:
        expanded = str(ord(ch) - 55) if ch.isalpha() else ch
        for digit in expanded:
            remainder = (remainder * 10 + int(digit)) % 97
    return remainder == 1


def _replace_iban(text: str) -> str:
    # The candidate regex permits spaces for printed IBANs. It may also
    # consume a following word. Test complete token-boundary prefixes rather
    # than validating only the greedy match. Scan overlapping starts so a
    # neighbouring identifier cannot be lost in a rejected candidate.
    result = []
    last = 0
    for start in re.finditer(r"(?<![A-Z0-9])(?=[A-Z]{2}\d{2})", text, re.I | re.ASCII):
        if start.start() < last:
            continue
        match = _IBAN_RE.match(text, start.start())
        if not match:
            continue
        raw = match.group(0)
        ends = [len(raw)] + [m.start() for m in re.finditer(r"[ -]", raw)]
        # Italy has a fixed 27-character IBAN. For other countries keep the
        # existing checksum policy and prefer the longest valid boundary.
        valid = [end for end in ends if _iban_valid(raw[:end])
                 and (not raw.upper().startswith('IT') or len(re.sub(r'[ -]', '', raw[:end])) == 27)]
        if valid:
            result.extend((text[last:start.start()], '[IBAN]'))
            last = start.start() + max(valid)
    result.append(text[last:])
    return ''.join(result)


def _replace_cards(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        return "[CARTA]" if _luhn_valid(raw) else raw

    return _CARD_RE.sub(repl, text)


def _replace_ipv4(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        try:
            ipaddress.ip_address(raw)
        except ValueError:
            return raw
        return "[IP]"

    return _IPV4_RE.sub(repl, text)


def redact_sensitive_text(value: object) -> str:
    """Redact common sensitive identifiers for UI/report presentation only.

    This function is intentionally deterministic and local. It does not alter indexed
    content or model prompts and therefore must never be treated as anonymisation.
    """
    text = str(value)
    if not text:
        return text

    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[SEGRETO]", text)
    text = _EMAIL_RE.sub("[EMAIL]", text)
    text = _CF_RE.sub("[CODICE_FISCALE]", text)
    text = _replace_iban(text)
    text = _replace_cards(text)
    text = _PHONE_RE.sub("[TELEFONO]", text)
    text = _replace_ipv4(text)
    text = _WINDOWS_PATH_RE.sub("[PERCORSO]", text)
    text = _POSIX_PATH_RE.sub("[PERCORSO]", text)
    return text
