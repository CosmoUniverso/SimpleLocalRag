"""Minimal, dependency-free, HTML-escaped Qt rich-text rendering.

No QWebEngine, local HTML/JS or untrusted Markdown execution. The UI accepts
only text and role identifiers and never embeds raw model output as HTML.
"""
from __future__ import annotations

from html import escape

ROLE_STYLES = {
    "Tu": ("TU", "#202a47", "#7889d9", "#eaf0ff"),
    "AI": ("RISPOSTA AI", "#191e37", "#8574ec", "#f3f4ff"),
    "Sistema": ("SISTEMA", "#172634", "#3a7c95", "#b7d4e4"),
}


def render_conversation(entries: list[tuple[str, str]]) -> str:
    """Return readable, role-separated HTML without allowing document HTML injection."""
    cards = []
    for role, message in entries:
        label, background, accent, foreground = ROLE_STYLES.get(
            role, ("MESSAGGIO", "#192235", "#52617b", "#eaf0ff")
        )
        # Escaping happens before converting line breaks. URLs are text, not links.
        body = escape(str(message) or "…", quote=True).replace("\n", "<br/>")
        cards.append(
            '<table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:12px;">'
            '<tr><td style="padding:11px 14px; '
            f'background-color:{background}; border-left:3px solid {accent}; color:{foreground};">'
            f'<p style="color:{accent};font-size:11px;font-weight:700;margin:0 0 5px 0;">{label}</p>'
            f'<p style="font-size:14px;line-height:1.45;margin:0;">{body}</p>'
            '</td></tr></table>'
        )
    return ''.join(cards) if cards else '<p style="color:#94a5c6">La conversazione apparirà qui.</p>'


def format_terminal_report(api, question, response, chunks, *, verified_refs=(),
                           metrics=None, status="completed"):
    """Opt-in presentation export via the existing redaction/source APIs.

    Return only displayable fields: never serialize raw chunks, URIs, prompts,
    internal reasoning, DB contents or runtime stderr. Caller owns stdout.
    """
    import json
    from src.source_presentation import cited_card_refs
    redact = api.redact_for_display
    cards = (api.get_source_cards(chunks) or []) if status == "completed" else []
    report = {
        "status": status,
        "question": redact(question),
        "answer": redact(response),
        "sources": [{"label": redact(card.label), "reference": redact(card.reference),
                     "excerpt": redact(card.excerpt),
                     "cited_verified_refs": list(cited_card_refs(card.reference, verified_refs))}
                    for card in cards],
        "metrics": ({"elapsed_s": metrics.elapsed_s,
                     "time_to_first_output_s": metrics.time_to_first_output_s,
                     "output_chars": metrics.output_chars} if metrics is not None else None),
        "redaction_enabled": api.is_sensitive_data_redaction_enabled(),
    }
    # ASCII-safe JSONL: one physical line even with newline-bearing text.
    return "SLR_REPORT " + json.dumps(report, ensure_ascii=True, allow_nan=False)
