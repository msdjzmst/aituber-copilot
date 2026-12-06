import asyncio
import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.tts.base import TTSRequest
from aituber.tts.dummy import DummyTTSClient
from aituber.tts.queue import CancelableTTSQueue, SpeechJob
from aituber.tts.router import TTSRouter


@pytest.mark.asyncio
async def test_tts_queue_cancel_all_stops_current_playback():
    player = InterruptibleMemoryAudioPlayer()
    router = TTSRouter(DummyTTSClient(chunk_count=100, delay_sec=0.005))
    queue = CancelableTTSQueue(router=router, player=player)
    await queue.start()
    await queue.enqueue(SpeechJob(TTSRequest("長い音声です。")))
    await asyncio.sleep(0.02)
    await queue.cancel_all("test")
    assert any(r.stopped for r in player.records)
    await queue.close()
