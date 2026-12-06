"""Unit tests for CommentQueue (FIFO + bounded + seen_users).

Verifies:
- FIFO order
- max_size overflow drops head
- pop_with_user_state reports first-seen accurately and updates state
- snapshot is non-destructive
"""

from __future__ import annotations

from datetime import datetime

import pytest

from aituber.comments.queue import CommentQueue
from aituber.comments.youtube_stream import LiveComment


def _make_comment(*, channel_id: str = "UC1", text: str = "hello", msg_id: str = "M1") -> LiveComment:
    return LiveComment(
        message_id=msg_id,
        author_channel_id=channel_id,
        author_display_name="viewer",
        display_message=text,
        published_at=datetime.fromtimestamp(0),
    )


@pytest.mark.asyncio
async def test_fifo_order() -> None:
    q = CommentQueue(max_size=10)
    await q.put(_make_comment(msg_id="A"))
    await q.put(_make_comment(msg_id="B"))
    await q.put(_make_comment(msg_id="C"))
    assert q.size() == 3

    a = await q.pop_with_user_state()
    b = await q.pop_with_user_state()
    c = await q.pop_with_user_state()
    assert a is not None and a[0].message_id == "A"
    assert b is not None and b[0].message_id == "B"
    assert c is not None and c[0].message_id == "C"
    assert await q.pop_with_user_state() is None
    assert q.is_empty()


@pytest.mark.asyncio
async def test_max_size_drops_head() -> None:
    q = CommentQueue(max_size=2)
    await q.put(_make_comment(msg_id="A"))
    await q.put(_make_comment(msg_id="B"))
    await q.put(_make_comment(msg_id="C"))  # A が drop される
    assert q.size() == 2
    first = await q.pop_with_user_state()
    second = await q.pop_with_user_state()
    assert first is not None and first[0].message_id == "B"
    assert second is not None and second[0].message_id == "C"


@pytest.mark.asyncio
async def test_seen_users_first_then_returning() -> None:
    q = CommentQueue(max_size=5)
    await q.put(_make_comment(channel_id="UC_A", msg_id="A1"))
    await q.put(_make_comment(channel_id="UC_B", msg_id="B1"))
    await q.put(_make_comment(channel_id="UC_A", msg_id="A2"))

    r1 = await q.pop_with_user_state()
    r2 = await q.pop_with_user_state()
    r3 = await q.pop_with_user_state()
    assert r1 is not None and r1[1] is True   # UC_A 初回
    assert r2 is not None and r2[1] is True   # UC_B 初回
    assert r3 is not None and r3[1] is False  # UC_A 2 回目


@pytest.mark.asyncio
async def test_snapshot_is_nondestructive() -> None:
    q = CommentQueue(max_size=10)
    await q.put(_make_comment(msg_id="A"))
    await q.put(_make_comment(msg_id="B"))

    snap = q.snapshot()
    assert [c.message_id for c in snap] == ["A", "B"]
    # snapshot 後も queue が変わらない
    assert q.size() == 2
    first = await q.pop_with_user_state()
    assert first is not None and first[0].message_id == "A"
