from __future__ import annotations

from dataclasses import dataclass

from aituber.memory.retriever import ActiveMemory

from .rules import ComedyMode, can_use_comedy


@dataclass(slots=True)
class ComedySuggestion:
    line: str
    source: str
    risk_level: str = "low"
    running_gag_id: int | None = None


class ComedyEngine:
    def suggest(
        self,
        *,
        mode: ComedyMode | str,
        current_text: str,
        active_memory: list[ActiveMemory],
    ) -> ComedySuggestion | None:
        if not can_use_comedy(mode):
            return None
        for mem in active_memory:
            if mem.source == "running_gag" and mem.callback_line:
                return ComedySuggestion(mem.callback_line, source="running_gag", running_gag_id=mem.source_id)
        if "壁" in current_text and "通路" in current_text:
            return ComedySuggestion("すみません、壁を未来の通路として見ていました。", source="ai_mistake")
        return None
