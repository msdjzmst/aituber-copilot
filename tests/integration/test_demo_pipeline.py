"""Integration smoke for the Phase 1 pipeline wiring.

These tests do not need a running Ollama or AivisSpeech engine. They use:
- a fake streaming Ollama client (matching ``OllamaClient.stream_response``)
- the existing ``DummyTTSClient`` for synthesis
- the existing ``InterruptibleMemoryAudioPlayer`` for playback
- the real ``JapaneseResponseChunker``

Goal: prove that ``demo.run_turn()`` correctly fans out
LLM stream → chunker → TTS → player, and that an external interrupt
flips ``PlaybackRecord.stopped``.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.core.bus import EventBus
from aituber.core.events import EventType
from aituber.demo import run_turn
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker
from aituber.tts.dummy import DummyTTSClient


class _FakeOllama:
    """Minimal duck-typed stand-in for ``OllamaClient.stream_response``."""

    def __init__(self, deltas: list[str]) -> None:
        self._deltas = deltas

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        for d in self._deltas:
            await asyncio.sleep(0)  # cooperative yield
            yield d


@pytest.mark.asyncio
async def test_run_turn_fans_out_chunks_to_player() -> None:
    """Two LLM sentences should land as ≥2 distinct player records, all
    completed normally (no `.stopped` flag) on a non-interrupted turn."""

    # JapaneseResponseChunker only flushes a "、" after 25+ buffered chars,
    # but flushes immediately on "。". Use period boundaries so we get two
    # discrete chunks → two player records.
    ollama = _FakeOllama(["こんにちは。", "今日はいい天気ですね。"])
    tts = DummyTTSClient(chunk_count=3, delay_sec=0.001)
    player = InterruptibleMemoryAudioPlayer()
    chunker = JapaneseResponseChunker(ChunkerConfig())

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=chunker,
        player=player,
        log=logging.getLogger("test_demo_pipeline"),
    )

    assert len(player.records) >= 2, (
        f"expected ≥2 playback records (one per sentence chunk), got {len(player.records)}"
    )
    assert all(not r.stopped for r in player.records), (
        f"no record should be marked stopped on a clean turn, got {player.records!r}"
    )


@pytest.mark.asyncio
async def test_run_turn_stop_marks_records_interrupted() -> None:
    """Calling ``player.stop_now()`` mid-playback must surface as a
    record with ``stopped=True``."""

    ollama = _FakeOllama(["長い、", "応答ですね。", "もうひとつ。"])
    # chunk_count high + delay big enough that playback definitely overlaps
    # with our stop_now() call below.
    tts = DummyTTSClient(chunk_count=200, delay_sec=0.005)
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(bus=bus)
    chunker = JapaneseResponseChunker(ChunkerConfig())

    # Subscribe to the bus *before* starting the turn so we can deterministically
    # wait for PLAYBACK_START — replaces the previous sleep-poll loop that was
    # flaky under CI scheduling pressure.
    events = bus.subscribe()

    turn = asyncio.create_task(
        run_turn(
            "hello",
            ollama=ollama,
            tts=tts,
            chunker=chunker,
            player=player,
            log=logging.getLogger("test_demo_pipeline"),
        )
    )

    async def _await_playback_start() -> None:
        while True:
            event = await events.get()
            if event.type == EventType.PLAYBACK_START:
                return

    await asyncio.wait_for(_await_playback_start(), timeout=2.0)

    await player.stop_now("test")

    try:
        await asyncio.wait_for(turn, timeout=2.0)
    except (asyncio.CancelledError, asyncio.TimeoutError):
        pass
    finally:
        if not turn.done():
            turn.cancel()
            try:
                await turn
            except asyncio.CancelledError:
                pass

    assert player.records, "expected at least one playback record before interrupt"
    assert any(r.stopped for r in player.records), (
        f"at least one record must be marked stopped after stop_now, got {player.records!r}"
    )
