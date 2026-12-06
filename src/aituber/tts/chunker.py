from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(slots=True)
class ChunkerConfig:
    max_chars: int = 45
    idle_flush_ms: int = 300
    first_min_chars: int = 12
    first_max_chars: int = 30


class JapaneseResponseChunker:
    """Japanese response splitter for low-latency TTS.

    Rules:
    - Flush immediately at 。！？ or newline.
    - Flush at 、 only after at least 25 chars to avoid awkward tiny chunks.
    - Force flush at max_chars, or by caller via flush_idle_if_needed().
    """

    def __init__(self, config: ChunkerConfig | None = None) -> None:
        self.config = config or ChunkerConfig()
        self.buffer = ""
        self.last_update = time.monotonic()
        self.is_first = True

    def feed(self, text_delta: str) -> list[str]:
        if not text_delta:
            return []
        self.buffer += text_delta
        self.last_update = time.monotonic()
        return self._flush_ready()

    def flush_idle_if_needed(self) -> list[str]:
        elapsed_ms = (time.monotonic() - self.last_update) * 1000
        if self.buffer.strip() and elapsed_ms >= self.config.idle_flush_ms:
            text = self._pop_all()
            self.is_first = False
            return [text.strip()] if text.strip() else []
        return []

    def finish(self) -> list[str]:
        if not self.buffer.strip():
            return []
        text = self._pop_all()
        self.is_first = False
        return [text.strip()] if text.strip() else []

    def _flush_ready(self) -> list[str]:
        out: list[str] = []

        while True:
            idx = self._find_sentence_boundary()
            if idx is not None:
                out.append(self._pop(idx + 1))
                self.is_first = False
                continue

            if "、" in self.buffer and len(self.buffer) >= 25:
                comma_idx = self.buffer.find("、")
                out.append(self._pop(comma_idx + 1))
                self.is_first = False
                continue

            limit = self.config.first_max_chars if self.is_first else self.config.max_chars
            if len(self.buffer) >= limit:
                out.append(self._pop_all())
                self.is_first = False
                continue

            break

        return [x.strip() for x in out if x.strip()]

    def _find_sentence_boundary(self) -> int | None:
        positions = [self.buffer.find(x) for x in "。！？\n" if self.buffer.find(x) >= 0]
        return min(positions) if positions else None

    def _pop(self, n: int) -> str:
        s = self.buffer[:n]
        self.buffer = self.buffer[n:]
        return s

    def _pop_all(self) -> str:
        s = self.buffer
        self.buffer = ""
        return s
