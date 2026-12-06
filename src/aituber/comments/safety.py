from __future__ import annotations

import re
from collections.abc import Iterable


DANGEROUS_NAME_PATTERNS = [
    re.compile(r"https?://", re.I),
    re.compile(r"@everyone", re.I),
]

# Repo default stays empty. Operators supply phrases via youtube.ng_words.
NG_WORDS: set[str] = set()


def is_safe_display_name(name: str) -> bool:
    if not name or len(name) > 40:
        return False
    return not any(p.search(name) for p in DANGEROUS_NAME_PATTERNS)


def is_safe_comment_text(text: str, *, ng_words: Iterable[str] | None = None) -> bool:
    if not text or len(text) > 500:
        return False
    words = set(NG_WORDS) if ng_words is None else {str(w) for w in ng_words if str(w)}
    if not words:
        return True
    lowered = text.lower()
    return not any(word.lower() in lowered for word in words)
