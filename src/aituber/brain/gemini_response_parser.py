from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class ParsedGeminiDelta:
    text: str = ""
    interrupted: bool = False
    turn_complete: bool = False


def strip_leading_fillers(text: str) -> str:
    fillers = ["えーっと、", "えーっと", "そうですね、", "そうですね", "んー、", "んー", "それは、", "それは", "なるほど、", "なるほど"]
    out = text.lstrip()
    changed = True
    while changed:
        changed = False
        for f in fillers:
            if out.startswith(f):
                out = out[len(f):].lstrip()
                changed = True
    return out
