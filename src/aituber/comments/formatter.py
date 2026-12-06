from __future__ import annotations

from .youtube_stream import LiveComment
from .safety import is_safe_display_name


def format_greeting(comment: LiveComment, greeting_type: str) -> str:
    name = comment.author_display_name if is_safe_display_name(comment.author_display_name) else "新しく来てくれた方"
    if greeting_type == "first_time":
        return f"{name}さん、こんばんは。来てくれてありがとうございます。" if name != "新しく来てくれた方" else "新しく来てくれた方、こんばんは。コメントありがとうございます。"
    if greeting_type == "regular":
        return f"{name}さん、いつもありがとうございます。今日もよろしくお願いします。"
    if greeting_type == "long_time_no_see":
        return f"{name}さん、お久しぶりです。また来てくれてありがとうございます。"
    return f"{name}さん、今日もありがとうございます。"


def format_comment_read(comment: LiveComment) -> str:
    name = comment.author_display_name if is_safe_display_name(comment.author_display_name) else "コメント"
    if name == "コメント":
        return f"コメントです。{comment.display_message}"
    return f"{name}さんから、{comment.display_message}"
