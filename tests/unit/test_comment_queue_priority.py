import pytest
from datetime import datetime

from aituber.comments.queue import CommentQueue
from aituber.comments.youtube_stream import LiveComment


def _c(*, text: str, message_type: str = "textMessageEvent", channel: str = "u") -> LiveComment:
    return LiveComment(
        message_id=text,
        author_channel_id=channel,
        author_display_name=channel,
        display_message=text,
        published_at=datetime.fromtimestamp(0),
        message_type=message_type,
        amount_display="¥500" if message_type.startswith("super") else None,
    )


@pytest.mark.asyncio
async def test_paid_events_jump_ahead_of_fifo_text() -> None:
    q = CommentQueue(max_size=5)
    await q.put(_c(text="first"))
    await q.put(_c(text="second"))
    await q.put(_c(text="sc", message_type="superChatEvent", channel="payer"))
    first = await q.pop_with_user_state()
    assert first is not None
    assert first[0].message_type == "superChatEvent"
    second = await q.pop_with_user_state()
    assert second is not None
    assert second[0].display_message == "first"
