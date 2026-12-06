"""CommentFilter: Phase 3.1 minimum filter for YouTube live chat.

Rejects comments that fail any of:
- message_type is not textMessageEvent (Super Chat / sticker / membership wait for Phase 3.3+)
- author_channel_id ∈ excluded_channel_ids (host's own / co-host accounts)
- display_message empty / 全角空白のみ
- display_message length > max_chars (default 200)
- author display_name fails is_safe_display_name (40 chars / no URLs)
- display_message fails is_safe_comment_text (500 chars / configured NG words)
"""

from __future__ import annotations

from dataclasses import dataclass, field

from aituber.comments.safety import is_safe_comment_text, is_safe_display_name
from aituber.comments.youtube_stream import LiveComment


@dataclass
class CommentFilterConfig:
    excluded_channel_ids: list[str] = field(default_factory=list)
    max_chars: int = 200
    ng_words: list[str] = field(default_factory=list)
    allowed_message_types: list[str] = field(
        default_factory=lambda: ["textMessageEvent"]
    )


class CommentFilter:
    def __init__(self, config: CommentFilterConfig) -> None:
        self.config = config

    def accept(self, comment: LiveComment) -> bool:
        if comment.message_type not in self.config.allowed_message_types:
            return False
        if comment.author_channel_id in self.config.excluded_channel_ids:
            return False
        text = comment.display_message or ""
        # 半角・全角空白を除いた残りが空なら reject
        stripped = text.strip().replace("　", "").strip()
        if not stripped:
            return False
        if len(text) > self.config.max_chars:
            return False
        if not is_safe_display_name(comment.author_display_name):
            return False
        if not is_safe_comment_text(text, ng_words=self.config.ng_words):
            return False
        return True
