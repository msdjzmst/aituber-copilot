from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(slots=True)
class ScreenFrame:
    ts: datetime
    jpeg_bytes: bytes
    label: str


class ScreenRingBuffer:
    def __init__(self, maxlen: int = 5) -> None:
        self.frames: deque[ScreenFrame] = deque(maxlen=maxlen)

    def add(self, frame: ScreenFrame) -> None:
        self.frames.append(frame)

    def latest_one(self) -> list[ScreenFrame]:
        return [self.frames[-1]] if self.frames else []

    def latest_many(self) -> list[ScreenFrame]:
        return list(self.frames)

    def labels_for_gemini(self) -> str:
        n = len(self.frames)
        if n == 0:
            return "スクリーンショットはありません。"
        if n == 1:
            return "以下は現在のゲーム画面です。見える範囲だけで短く答えてください。"
        seconds = (n - 1) * 3
        labels = ", ".join([f"t=-{seconds - i*3}s" for i in range(n - 1)] + ["now"])
        return f"以下は直近約{seconds}秒のゲーム画面です。{n}枚は時系列順で、{labels}です。見える範囲だけで短く答えてください。"


def make_frame(jpeg_bytes: bytes, label: str = "now") -> ScreenFrame:
    return ScreenFrame(ts=datetime.now(timezone.utc), jpeg_bytes=jpeg_bytes, label=label)
