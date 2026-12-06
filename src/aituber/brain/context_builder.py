from __future__ import annotations

from dataclasses import dataclass, field

from aituber.memory.retriever import ActiveMemory


@dataclass(slots=True)
class ActiveContext:
    host_utterance: str | None = None
    active_comment: str | None = None
    game_state: str | None = None
    memories: list[ActiveMemory] = field(default_factory=list)
    mode: str = "assist"

    def to_prompt_text(self) -> str:
        lines: list[str] = []
        if self.active_comment:
            lines.append(f"[直前コメント]\n{self.active_comment}")
        if self.game_state:
            lines.append(f"[現在のゲーム状態]\n{self.game_state}")
        if self.memories:
            mem = "\n".join(f"- {m.summary}" for m in self.memories[:5])
            lines.append(f"[関連する過去メモ]\n{mem}")
        if self.host_utterance:
            lines.append(f"[配信者の発話]\n{self.host_utterance}")
        return "\n\n".join(lines)
