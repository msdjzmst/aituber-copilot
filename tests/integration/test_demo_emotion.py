"""Phase 2.1: emotion-tag → VTS hotkey integration tests.

Verifies run_turn() extracts <emotion>label</emotion> tags from the LLM
stream, routes them to vts.set_expression_by_emotion, applies cooldown +
graceful degradation, and never lets a tag slip into the TTS pipeline.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.brain.emotion_parser import EmotionCooldown
from aituber.demo import run_turn
from aituber.tts.base import TTSRequest
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker


class _FakeOllama:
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
            await asyncio.sleep(0)
            yield d


class _SpyTTSClient:
    name = "spy"

    def __init__(self) -> None:
        self.requests: list[str] = []

    async def warmup(self) -> None:
        return None

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        self.requests.append(req.text)
        yield b"\x00\x00"


def _make_vts(*, set_expression_side_effect: Any = None) -> Any:
    vts = type("MockVTS", (), {})()
    vts.set_expression_by_emotion = AsyncMock(side_effect=set_expression_side_effect)
    return vts


def _make_chunker() -> JapaneseResponseChunker:
    return JapaneseResponseChunker(ChunkerConfig())


async def test_emotion_triggered_when_tag_present(caplog) -> None:
    caplog.set_level(logging.INFO)
    ollama = _FakeOllama(["こん", "<emotion>happy</emotion>", "にちは。"])
    tts = _SpyTTSClient()
    vts = _make_vts()
    mapping = {"happy": "hk_smile"}

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_emotion.triggered"),
        vts=vts,
        emotion_hotkeys=mapping,
        emotion_cooldown=EmotionCooldown(cooldown_sec=0.0),
    )

    vts.set_expression_by_emotion.assert_awaited_once_with("happy", mapping=mapping)
    assert tts.requests, "TTS should have received at least one chunk"
    assert all("<emotion>" not in t and "</emotion>" not in t for t in tts.requests), (
        f"emotion tag must not leak into TTS, got {tts.requests!r}"
    )
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[EMOTION] triggered happy -> hotkey hk_smile" in m for m in msgs)


async def test_no_vts_does_not_call_anything(caplog) -> None:
    caplog.set_level(logging.INFO)
    ollama = _FakeOllama(["こん", "<emotion>happy</emotion>", "にちは。"])
    tts = _SpyTTSClient()

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_emotion.no_vts"),
        vts=None,
        emotion_hotkeys={"happy": "hk_smile"},
        emotion_cooldown=EmotionCooldown(cooldown_sec=0.0),
    )

    assert tts.requests, "TTS should still receive clean text"
    assert all("<emotion>" not in t for t in tts.requests)
    msgs = [r.getMessage() for r in caplog.records]
    assert not any("[EMOTION] triggered" in m for m in msgs)


async def test_cooldown_suppresses_repeat(caplog) -> None:
    caplog.set_level(logging.INFO)
    ollama = _FakeOllama(
        [
            "<emotion>happy</emotion>",
            "やった。",
            "<emotion>happy</emotion>",
            "うれしい。",
        ]
    )
    tts = _SpyTTSClient()
    vts = _make_vts()
    mapping = {"happy": "hk_smile"}

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_emotion.cooldown"),
        vts=vts,
        emotion_hotkeys=mapping,
        emotion_cooldown=EmotionCooldown(cooldown_sec=60.0),
    )

    assert vts.set_expression_by_emotion.await_count == 1, (
        f"expected exactly one trigger under cooldown, got {vts.set_expression_by_emotion.await_count}"
    )
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[EMOTION] happy skipped (cooldown)" in m for m in msgs)


async def test_unknown_emotion_logs_and_continues(caplog) -> None:
    caplog.set_level(logging.INFO)
    ollama = _FakeOllama(["<emotion>angry</emotion>", "ふん。"])
    tts = _SpyTTSClient()
    vts = _make_vts()
    mapping = {"happy": "hk_smile"}

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_emotion.unknown"),
        vts=vts,
        emotion_hotkeys=mapping,
        emotion_cooldown=EmotionCooldown(cooldown_sec=0.0),
    )

    vts.set_expression_by_emotion.assert_not_awaited()
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[EMOTION] angry ignored (not in emotion_hotkeys)" in m for m in msgs)


async def test_trigger_failure_does_not_break_turn(caplog) -> None:
    caplog.set_level(logging.WARNING)
    ollama = _FakeOllama(["<emotion>happy</emotion>", "やあ。"])
    tts = _SpyTTSClient()
    vts = _make_vts(set_expression_side_effect=RuntimeError("boom"))
    mapping = {"happy": "hk_smile"}

    await run_turn(
        "hello",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_emotion.failure"),
        vts=vts,
        emotion_hotkeys=mapping,
        emotion_cooldown=EmotionCooldown(cooldown_sec=0.0),
    )

    assert tts.requests, "turn should complete and reach TTS even if VTS fails"
    msgs = [r.getMessage() for r in caplog.records]
    assert any(
        "[WARN] emotion trigger failed:" in m and "RuntimeError" in m and "boom" in m
        for m in msgs
    )
