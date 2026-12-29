"""Require a direct request before a proposed write can reach confirmation."""

import re

_REQUEST_PREFIX = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would|will) you (?:please )?|"
    r"i (?:want|need|would like) (?:you )?to |help me )?(?:please )?"
)
_QUOTED = re.compile(r'```[\s\S]*?```|`[^`]*`|"[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)\x27[^\x27]*\x27(?!\w)')
_CASE_REQUEST = r"(?:open (?:a |an |new )|(?:raise|file|submit|create|start|lodge|make) )(?:(?:a|an|my|the|same|that|this|new) )*"
_READ_COMMAND = re.compile(r"^(?:check|find|show|list|explain|cite|compare|summarize|give|look up)\b")
_INDIRECT = re.compile(r"\b(?:how (?:to|do|can|would)|what (?:happens|if)|steps to|whether|ways to)\b")
_INTENT = {
    "block_card": re.compile(
        r"^block (?:(?:my |this |that |the )?(?:(?:debit|credit|visa|mastercard|stolen|lost) )?card\b"
        r"|(?:my |the )?(?:visa|mastercard|\d{4})\b|(?:it|this|that)$)"
    ),
    "raise_complaint": re.compile(
        _CASE_REQUEST + r"complaint\b|^complaint (?:for|about|on|regarding)\b|^complain (?:about|on|regarding)\b|"
        r"^dispute (?!polic(?:y|ies)\b|rules?\b|status\b|process\b|history\b|deadlines?\b)\S|"
        r"^report (?:(?:this|that|the|my) )?(?:(?:duplicate|failed|unrecognized) )?(?:payment|transaction|charge)\b"
    ),
    "create_ticket": re.compile(_CASE_REQUEST + r"(?:support )?(?:ticket|tickrt)\b"),
}


def _action_clauses(text: str):
    for sentence in re.split(r"[.!?;\n]+", text):
        parts = re.split(r"\band (?:then )?", sentence)
        first = _REQUEST_PREFIX.sub("", " ".join(parts[0].split()).strip(" ,"))
        yield first
        # A conjunction can join explicit commands. In a question about how
        # an operation works, the conjunction can also be part of that question.
        if not _INDIRECT.search(first) and (_READ_COMMAND.match(first) or
                any(pattern.match(first) for pattern in _INTENT.values())):
            for part in parts[1:]:
                yield _REQUEST_PREFIX.sub("", " ".join(part.split()).strip(" ,"))


def allowed_writes(question: str, last_action: str | None, focus: str | None) -> set[str]:
    """Match direct action clauses in the latest request only."""
    text = _QUOTED.sub(" ", question.casefold())
    if re.search(r"\b(?:never mind|don['’]t do (?:it|anything)|do not do (?:it|anything))\b", text):
        return set()
    result = set()
    for clause in _action_clauses(text):
        result.update(action for action, pattern in _INTENT.items() if pattern.match(clause))
        if (clause in ("open it again", "create it again") and last_action == "create_ticket"
                and focus == "ticket"):
            result.add("create_ticket")
    return result
