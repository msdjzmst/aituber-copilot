from __future__ import annotations

import re


DANGEROUS_NAME_PATTERNS = [
    re.compile(r"https?://", re.I),
    re.compile(r"@everyone", re.I),
]

NG_WORDS = {
    # Keep this list intentionally tiny in the repo. Operators should configure
    # their own dictionary for production.
}


def is_safe_display_name(name: str) -> bool:
    if not name or len(name) > 40:
        return False
    return not any(p.search(name) for p in DANGEROUS_NAME_PATTERNS)


def is_safe_comment_text(text: str) -> bool:
    if not text or len(text) > 500:
        return False
    lowered = text.lower()
    return not any(word in lowered for word in NG_WORDS)
