from datetime import datetime, timezone
from aituber.comments.selector import CommentSelector
from aituber.comments.youtube_stream import LiveComment


def comment(text: str) -> LiveComment:
    return LiveComment(
        message_id="m1",
        author_channel_id="c1",
        author_display_name="山田",
        display_message=text,
        published_at=datetime.now(timezone.utc),
    )


def test_first_comment_is_read():
    sel = CommentSelector()
    d = sel.decide(comment("こんばんは"), is_first_comment_this_stream=True, greeting_line="山田さん、こんばんは。")
    assert d.read_now
    assert d.reason == "first_comment"


def test_question_is_read():
    sel = CommentSelector()
    d = sel.decide(comment("これはどこに行けばいい？"), is_first_comment_this_stream=False)
    assert d.read_now
    assert d.reason == "question"
