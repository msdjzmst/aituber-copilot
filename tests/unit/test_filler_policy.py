from datetime import datetime, timedelta, timezone

from aituber.filler.library import FillerClip, FillerLibrary
from aituber.filler.policy import FillerPolicy


def library():
    return FillerLibrary([
        FillerClip(
            id="screen_check_001",
            text="画面見ますね。",
            audio_path="x.wav",
            duration_ms=800,
            category="screen",
            valid_actions={"screen_one", "screen_many"},
            valid_modes={"assist", "comedy_light"},
            cooldown_sec=60,
            max_uses_per_stream=2,
        ),
        FillerClip(
            id="normal_001",
            text="えーっと……",
            audio_path="y.wav",
            duration_ms=600,
            category="normal",
            valid_actions={"screen_one", "general_talk"},
            valid_modes={"assist"},
            cooldown_sec=60,
            max_uses_per_stream=2,
        ),
    ])


def test_no_filler_when_latency_low():
    p = FillerPolicy(library())
    d = p.decide(action="screen_one", comedy_mode="assist", expected_latency_ms=500, answer_first_chunk_ready=False, state="idle")
    assert not d.should_play
    assert d.reason == "latency_too_low"


def test_selects_screen_filler():
    p = FillerPolicy(library())
    d = p.decide(action="screen_many", comedy_mode="assist", expected_latency_ms=900, answer_first_chunk_ready=False, state="idle")
    assert d.should_play
    assert d.clip and d.clip.id == "screen_check_001"


def test_global_cooldown_blocks_reuse():
    p = FillerPolicy(library(), global_cooldown_sec=20)
    now = datetime.now(timezone.utc)
    d = p.decide(action="screen_many", comedy_mode="assist", expected_latency_ms=900, answer_first_chunk_ready=False, state="idle", now=now)
    assert d.clip is not None
    p.record_used(d.clip, now=now)
    d2 = p.decide(action="screen_many", comedy_mode="assist", expected_latency_ms=900, answer_first_chunk_ready=False, state="idle", now=now + timedelta(seconds=10))
    assert not d2.should_play
    assert d2.reason == "global_cooldown"
