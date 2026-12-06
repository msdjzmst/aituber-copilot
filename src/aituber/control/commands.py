from __future__ import annotations

from enum import Enum


class Command(str, Enum):
    SCREEN_ONE = "screen_one"
    SCREEN_MANY = "screen_many"
    COMMENT_TALK = "comment_talk"
    STOP = "stop"
    READ_NEXT_COMMENT = "read_next_comment"
    SAVE_BIT = "save_bit"
    BLOCK_BIT = "block_bit"
