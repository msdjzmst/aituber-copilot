from aituber.tts.chunker import JapaneseResponseChunker, ChunkerConfig


def test_sentence_flushes_by_period():
    c = JapaneseResponseChunker()
    chunks = c.feed("右前方から来たように見えます。今は左に下がった方が安全そうです。")
    assert chunks == ["右前方から来たように見えます。", "今は左に下がった方が安全そうです。"]


def test_comma_flushes_only_after_25_chars():
    c = JapaneseResponseChunker(ChunkerConfig(max_chars=100, first_max_chars=100))
    assert c.feed("短く、") == []
    chunks = c.feed("ここから二十五文字以上たまってから区切ります")
    assert chunks[0].endswith("、")


def test_force_flush_by_max_chars():
    c = JapaneseResponseChunker(ChunkerConfig(max_chars=10, first_max_chars=10))
    chunks = c.feed("あ" * 11)
    assert chunks == ["あ" * 11]


def test_finish_flushes_remaining():
    c = JapaneseResponseChunker()
    assert c.feed("まだ途中") == []
    assert c.finish() == ["まだ途中"]
