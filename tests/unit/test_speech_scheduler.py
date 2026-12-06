import asyncio
import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.filler.library import FillerClip, FillerLibrary
from aituber.filler.policy import FillerDecision, FillerPolicy
from aituber.filler.scheduler import SchedulerConfig, SpeechScheduler
from aituber.tts.dummy import DummyTTSClient
from aituber.tts.router import TTSRouter


@pytest.mark.asyncio
async def test_scheduler_plays_filler_before_answer():
    player = InterruptibleMemoryAudioPlayer()
    router = TTSRouter(DummyTTSClient(chunk_count=1, delay_sec=0.001))
    clip = FillerClip(
        id="screen_check_001",
        text="画面見ますね。",
        audio_path="x.wav",
        duration_ms=10,
        category="screen",
        valid_actions={"screen_one"},
        valid_modes={"assist"},
        cooldown_sec=60,
        max_uses_per_stream=5,
    )
    policy = FillerPolicy(FillerLibrary([clip]), global_cooldown_sec=0)
    scheduler = SpeechScheduler(player=player, tts_router=router, filler_policy=policy, config=SchedulerConfig(answer_gap_ms=1))
    await scheduler.maybe_play_filler(FillerDecision(True, clip, "test"))
    await scheduler.play_answer_text("右前方から来たように見えます。")
    labels = [r.label for r in player.records]
    assert labels[0].startswith("filler:")
    assert labels[1] == "answer"


@pytest.mark.asyncio
async def test_scheduler_interrupt_stops_everything():
    player = InterruptibleMemoryAudioPlayer()
    router = TTSRouter(DummyTTSClient(chunk_count=100, delay_sec=0.005))
    scheduler = SpeechScheduler(player=player, tts_router=router)
    task = asyncio.create_task(scheduler.play_answer_text("長い返答です。", label="answer"))
    await asyncio.sleep(0.01)
    await scheduler.interrupt("test_interrupt")
    await asyncio.sleep(0.01)
    assert any(r.stopped for r in player.records)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
