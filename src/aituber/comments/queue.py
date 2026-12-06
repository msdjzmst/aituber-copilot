"""CommentQueue: bounded FIFO with session-local seen_users tracking.

Phase 3.1 design:
- max_size 超過で head drop (= 最古のコメを捨てる、 最新優先)
- pop_with_user_state は (comment, is_first_seen) を返す
- seen_users は session-local の set[str] (= author_channel_id)
- 永続化なし: viewer_profiles 永続化は Phase 3.2 で repo 連携
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque

from aituber.comments.youtube_stream import LiveComment

log = logging.getLogger(__name__)


class CommentQueue:
    def __init__(self, *, max_size: int = 5) -> None:
        self._dq: deque[LiveComment] = deque()
        self._max_size = max_size
        self._seen_users: set[str] = set()
        self._lock = asyncio.Lock()

    async def put(self, comment: LiveComment) -> None:
        async with self._lock:
            if len(self._dq) >= self._max_size:
                dropped = self._dq.popleft()
                log.warning(
                    "[YOUTUBE] queue full (size=%d), dropped head: %r from %s",
                    self._max_size,
                    dropped.display_message[:30],
                    dropped.author_display_name,
                )
            # Paid / membership events jump the FIFO so the host hears them first.
            if comment.is_paid_or_member_event:
                self._dq.appendleft(comment)
            else:
                self._dq.append(comment)

    async def pop_with_user_state(self) -> tuple[LiveComment, bool] | None:
        """Return (comment, is_first_seen) or None if empty.

        Updates seen_users state at pop time (= 初回判定は pop 時点のスナップショット)。
        """
        async with self._lock:
            if not self._dq:
                return None
            comment = self._dq.popleft()
            is_first = comment.author_channel_id not in self._seen_users
            if is_first:
                self._seen_users.add(comment.author_channel_id)
        return (comment, is_first)

    def is_empty(self) -> bool:
        return len(self._dq) == 0

    def size(self) -> int:
        return len(self._dq)

    def snapshot(self) -> list[LiveComment]:
        """Read-only copy for `:queue` REPL command (debug).

        Does not affect queue state or seen_users.
        """
        return list(self._dq)
