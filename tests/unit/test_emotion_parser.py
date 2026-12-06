"""Unit tests for the LLM-output emotion tag parser and cooldown.

Covers single-feed extraction, the awkward token-boundary cases (`"<em"` /
`"otion>happy"` / `"</emotion>"` arriving in three deltas), case insensitivity,
empty payloads, and trailing partial prefixes that need a `flush()` to drain.
"""

from __future__ import annotations

from aituber.brain.emotion_parser import EmotionCooldown, EmotionTagExtractor


def test_extractor_single_tag_in_one_feed() -> None:
    ex = EmotionTagExtractor()
    clean, emotions = ex.feed("hello <emotion>happy</emotion> world")
    assert emotions == ["happy"]
    assert clean == "hello  world"
    assert ex.flush() == ""


def test_extractor_split_across_three_deltas() -> None:
    ex = EmotionTagExtractor()
    c1, e1 = ex.feed("a<emo")
    c2, e2 = ex.feed("tion>happy")
    c3, e3 = ex.feed("</emotion>b")
    assert (c1, e1) == ("a", [])
    assert (c2, e2) == ("", [])
    assert e3 == ["happy"]
    assert c3 == "b"


def test_extractor_no_tag_returns_text_unchanged() -> None:
    ex = EmotionTagExtractor()
    clean, emotions = ex.feed("plain text")
    assert clean == "plain text"
    assert emotions == []


def test_extractor_multiple_tags_lowercased() -> None:
    ex = EmotionTagExtractor()
    clean, emotions = ex.feed("<emotion>happy</emotion>x<emotion>SURPRISED</emotion>")
    assert emotions == ["happy", "surprised"]
    assert clean == "x"


def test_extractor_partial_open_held_until_flush() -> None:
    ex = EmotionTagExtractor()
    c, e = ex.feed("<em")
    assert (c, e) == ("", [])
    assert ex.flush() == "<em"


def test_extractor_lone_lt_held_until_flush() -> None:
    ex = EmotionTagExtractor()
    c, e = ex.feed("hello<")
    assert (c, e) == ("hello", [])
    assert ex.flush() == "<"


def test_extractor_empty_tag_does_not_crash() -> None:
    ex = EmotionTagExtractor()
    clean, emotions = ex.feed("<emotion></emotion>")
    assert emotions == [""]
    assert clean == ""


def test_extractor_partial_close_after_open_does_not_leak() -> None:
    """Regression: a buffer holding `<emotion>happy` plus an incomplete
    closing tag like `</em` must NOT be flushed as plain text — the tag is
    still in flight and must be held until the closing `>` arrives."""

    ex = EmotionTagExtractor()
    c1, e1 = ex.feed("<emotion>happy")
    c2, e2 = ex.feed("</em")
    assert (c1, c2) == ("", "")
    assert (e1, e2) == ([], [])
    c3, e3 = ex.feed("otion>tail")
    assert e3 == ["happy"]
    assert c3 == "tail"


def test_extractor_unknown_tag_does_not_swallow_following_emotion() -> None:
    """A bogus `<other>` token gets flushed verbatim, but a real `<emotion>`
    later in the same buffer is still extracted (not buried under the bogus
    tag's `<` lookup)."""

    ex = EmotionTagExtractor()
    clean, emotions = ex.feed("<other>x<emotion>happy</emotion>tail")
    assert emotions == ["happy"]
    assert clean == "<other>xtail"


def test_cooldown_fires_first_then_skips_within_window() -> None:
    cd = EmotionCooldown(cooldown_sec=3.0)
    assert cd.should_fire("happy", now=100.0) is True
    assert cd.should_fire("happy", now=101.0) is False
    assert cd.should_fire("happy", now=102.99) is False
    assert cd.should_fire("happy", now=103.0) is True


def test_cooldown_is_per_emotion() -> None:
    cd = EmotionCooldown(cooldown_sec=3.0)
    assert cd.should_fire("happy", now=100.0) is True
    assert cd.should_fire("surprised", now=100.0) is True
    assert cd.should_fire("happy", now=100.5) is False
    assert cd.should_fire("surprised", now=100.5) is False


def test_cooldown_zero_always_fires() -> None:
    cd = EmotionCooldown(cooldown_sec=0.0)
    assert cd.should_fire("happy", now=100.0) is True
    assert cd.should_fire("happy", now=100.0) is True
    assert cd.should_fire("happy", now=100.0001) is True
