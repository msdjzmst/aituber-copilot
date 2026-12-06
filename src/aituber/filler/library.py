from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from aituber.core.config import packaged_text

_DEFAULT_FILLER_PATH = "assets/fillers/fillers.example.json"


@dataclass(slots=True)
class FillerClip:
    id: str
    text: str
    audio_path: str
    duration_ms: int
    category: str
    valid_actions: set[str]
    valid_modes: set[str]
    cooldown_sec: int
    max_uses_per_stream: int
    is_semantic_prefix: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "FillerClip":
        return cls(
            id=str(data["id"]),
            text=str(data["text"]),
            audio_path=str(data["audio_path"]),
            duration_ms=int(data["duration_ms"]),
            category=str(data["category"]),
            valid_actions=set(data.get("valid_actions", [])),
            valid_modes=set(data.get("valid_modes", [])),
            cooldown_sec=int(data.get("cooldown_sec", 60)),
            max_uses_per_stream=int(data.get("max_uses_per_stream", 5)),
            is_semantic_prefix=bool(data.get("is_semantic_prefix", False)),
        )


class FillerLibrary:
    def __init__(self, clips: list[FillerClip]) -> None:
        self.clips = clips
        self.by_id = {clip.id: clip for clip in clips}

    @classmethod
    def load(cls, path: str | Path) -> "FillerLibrary":
        p = Path(path)
        if p.is_file():
            raw = p.read_text(encoding="utf-8")
        elif str(path) == _DEFAULT_FILLER_PATH:
            raw = packaged_text("fillers.example.json")
        else:
            raw = p.read_text(encoding="utf-8")
        data = json.loads(raw)
        return cls([FillerClip.from_dict(item) for item in data])

    def candidates(self, *, action: str, mode: str) -> list[FillerClip]:
        return [c for c in self.clips if action in c.valid_actions and mode in c.valid_modes]
