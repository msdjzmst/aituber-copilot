from __future__ import annotations

from dataclasses import dataclass

from .safety import is_safe_comment_text
from .youtube_stream import LiveComment


@dataclass(slots=True)
class ReadDecision:
    read_now: bool
    priority: float
    reason: str
    formatted_text: str | None = None


class CommentSelector:
    def decide(
        self,
        comment: LiveComment,
        *,
        is_first_comment_this_stream: bool,
        greeting_line: str | None = None,
        current_state: str = "idle",
    ) -> ReadDecision:
        if current_state not in {"idle", "cooldown"}:
            return ReadDecision(False, 0, "bad_state")
        if not is_safe_comment_text(comment.display_message):
            return ReadDecision(False, 0, "unsafe_text")
        if is_first_comment_this_stream and greeting_line:
            return ReadDecision(True, 1.0, "first_comment", greeting_line)
        if "?" in comment.display_message or "？" in comment.display_message:
            return ReadDecision(True, 0.85, "question", f"{comment.author_display_name}さんから質問です。{comment.display_message}")
        if any(word in comment.display_message for word in ["左", "右", "回復", "敵", "ボス", "罠"]):
            return ReadDecision(True, 0.75, "game_related", f"{comment.author_display_name}さんから、{comment.display_message}")
        return ReadDecision(False, 0.2, "low_priority")
