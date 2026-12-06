"""Stream-side parser for `<emotion>label</emotion>` tags from LLM output.

The LLM emits Japanese narration interspersed with `<emotion>happy</emotion>`
markers that drive VTS expression hotkeys. Tag boundaries do not align with
token deltas — `"<em"`, `"otion>happy"`, `"</emotion>"` can arrive across
three feeds — so the extractor buffers any partial-tag prefix until it can
either complete it (extract the emotion) or invalidate it (flush as plain
text). The TTS pipeline must never see the tag itself.
"""
from __future__ import annotations

import re
import time


class EmotionTagExtractor:
    _TAG_RE = re.compile(r"<emotion>([^<]*)</emotion>", re.IGNORECASE)
    _OPEN = "<emotion>"

    def __init__(self) -> None:
        self._buf = ""

    def feed(self, delta: str) -> tuple[str, list[str]]:
        self._buf += delta
        emotions: list[str] = []
        while True:
            m = self._TAG_RE.search(self._buf)
            if m is None:
                break
            emotions.append(m.group(1).strip().lower())
            self._buf = self._buf[: m.start()] + self._buf[m.end() :]

        clean = ""
        while True:
            idx = self._buf.find("<")
            if idx == -1:
                clean += self._buf
                self._buf = ""
                break
            tail = self._buf[idx:]
            tail_l = tail.lower()
            if self._OPEN.startswith(tail_l) or tail_l.startswith(self._OPEN):
                # Either a partial open tag (e.g. "<em") or a completed
                # `<emotion>...` whose closing tag hasn't fully arrived yet —
                # hold the whole tail in the buffer until more deltas come.
                clean += self._buf[:idx]
                self._buf = tail
                break
            # The '<' starts something that is definitively not a recognised
            # emotion tag (e.g. another tag the LLM hallucinated). Flush it as
            # plain text and keep scanning the rest for real tag prefixes.
            clean += self._buf[: idx + 1]
            self._buf = self._buf[idx + 1 :]
        return clean, emotions

    def flush(self) -> str:
        out, self._buf = self._buf, ""
        return out


class EmotionCooldown:
    def __init__(self, cooldown_sec: float = 3.0) -> None:
        self._cooldown = cooldown_sec
        self._last: dict[str, float] = {}

    def should_fire(self, emotion: str, *, now: float | None = None) -> bool:
        t = now if now is not None else time.monotonic()
        last = self._last.get(emotion)
        if last is None or (t - last) >= self._cooldown:
            self._last[emotion] = t
            return True
        return False
