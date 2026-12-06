"""Unit tests for CommentFilter (Phase 3.1 minimum filter).

Verifies:
- excluded_channel_ids matches → reject
- empty / 全角空白 only → reject
- length > max_chars → reject
- safe + non-empty + non-excluded → accept
"""

from __future__ import annotations

from datetime import datetime

from aituber.comments.filter import CommentFilter, CommentFilterConfig
from aituber.comments.youtube_stream import LiveComment


def _make_comment(
    *, channel_id: str = "UC_VIEWER", name: str = "viewer", text: str = "hello"
) -> LiveComment:
    return LiveComment(
        message_id="MSG1",
        author_channel_id=channel_id,
        author_display_name=name,
        display_message=text,
        published_at=datetime.fromtimestamp(0),
    )


def test_reject_excluded_channel_id() -> None:
    cfg = CommentFilterConfig(excluded_channel_ids=["UC_HOST", "UC_SELF"])
    f = CommentFilter(cfg)
    assert f.accept(_make_comment(channel_id="UC_HOST")) is False
    assert f.accept(_make_comment(channel_id="UC_SELF")) is False
    # 通過するコメ
    assert f.accept(_make_comment(channel_id="UC_VIEWER")) is True


def test_reject_empty_or_whitespace_only() -> None:
    f = CommentFilter(CommentFilterConfig())
    assert f.accept(_make_comment(text="")) is False
    assert f.accept(_make_comment(text="   ")) is False
    assert f.accept(_make_comment(text="　　")) is False  # 全角空白
    assert f.accept(_make_comment(text=" 　 　 ")) is False
    assert f.accept(_make_comment(text="a")) is True


def test_reject_max_chars_exceeded() -> None:
    cfg = CommentFilterConfig(max_chars=10)
    f = CommentFilter(cfg)
    assert f.accept(_make_comment(text="0123456789")) is True  # 10 = boundary
    assert f.accept(_make_comment(text="01234567890")) is False  # 11 > 10


def test_accept_safe_normal_comment() -> None:
    f = CommentFilter(CommentFilterConfig())
    assert f.accept(_make_comment(text="お疲れ様", name="viewer1")) is True


def test_reject_configured_ng_words() -> None:
    f = CommentFilter(CommentFilterConfig(ng_words=["禁止語", "BADWORD"]))
    assert f.accept(_make_comment(text="これは禁止語です")) is False
    assert f.accept(_make_comment(text="say BADWORD please")) is False
    assert f.accept(_make_comment(text="say badword please")) is False
    assert f.accept(_make_comment(text="普通のコメント")) is True


def test_empty_ng_words_allows_text() -> None:
    f = CommentFilter(CommentFilterConfig(ng_words=[]))
    assert f.accept(_make_comment(text="何でも通る")) is True


def test_reject_unknown_message_types() -> None:
    f = CommentFilter(CommentFilterConfig())
    poll = _make_comment(text="vote now")
    poll.message_type = "pollEvent"
    assert f.accept(poll) is False


def test_accept_super_chat_and_empty_sticker() -> None:
    f = CommentFilter(CommentFilterConfig())
    super_chat = _make_comment(text="応援してます")
    super_chat.message_type = "superChatEvent"
    super_chat.amount_display = "¥500"
    assert f.accept(super_chat) is True
    sticker = _make_comment(text="")
    sticker.message_type = "superStickerEvent"
    sticker.amount_display = "¥100"
    assert f.accept(sticker) is True
