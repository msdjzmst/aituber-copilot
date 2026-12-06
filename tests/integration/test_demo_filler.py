"""Phase 2.3: filler integration tests.

Verifies that ``run_turn`` invokes a filler clip when the LLM's first delta
exceeds ``filler_min_latency_ms``, skips it when the LLM is fast enough,
ignores filler entirely when no policy is configured, and respects the
FillerPolicy cooldown across consecutive turns.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.demo import run_turn
from aituber.filler.library import FillerClip, FillerLibrary
from aituber.filler.policy import FillerPolicy
from aituber.filler.prerender import PrerenderedFillers
from aituber.tts.base import TTSRequest
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker


class _SlowOllama:
    """Yields the first delta only after ``delay_sec`` seconds, then drains
    the rest immediately. Lets tests exercise the filler timeout path
    deterministically."""

    def __init__(self, deltas: list[str], *, delay_sec: float) -> None:
        self._deltas = deltas
        self._delay = delay_sec

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        await asyncio.sleep(self._delay)
        for d in self._deltas:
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


def _make_chunker() -> JapaneseResponseChunker:
    return JapaneseResponseChunker(ChunkerConfig())


def _make_clip(clip_id: str = "normal_thinking_001") -> FillerClip:
    return FillerClip(
        id=clip_id,
        text="えーっと…",
        audio_path=f"x/{clip_id}.wav",
        duration_ms=10,
        category="normal",
        valid_actions={"general_talk"},
        valid_modes={"assist"},
        cooldown_sec=60,
        max_uses_per_stream=5,
    )


def _make_prerendered(clip_id: str, *, chunks: list[bytes] | None = None) -> PrerenderedFillers:
    pre = PrerenderedFillers()
    pre._by_id[clip_id] = chunks or [b"FILLER_AUDIO"]  # noqa: SLF001 — test fixture
    return pre


async def test_filler_fires_when_first_token_slow(caplog: pytest.LogCaptureFixture) -> None:
    """When the LLM stalls past ``filler_min_latency_ms`` the filler must
    play before the answer audio reaches the player."""
    caplog.set_level(logging.INFO)
    clip = _make_clip()
    library = FillerLibrary([clip])
    policy = FillerPolicy(library, min_expected_latency_ms=100, global_cooldown_sec=0)
    pre = _make_prerendered(clip.id)
    ollama = _SlowOllama(["こん", "にちは。"], delay_sec=0.4)
    tts = _SpyTTSClient()
    player = InterruptibleMemoryAudioPlayer()

    await run_turn(
        "hi",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=player,
        log=logging.getLogger("test_filler.fires"),
        filler_policy=policy,
        prerendered_fillers=pre,
        filler_min_latency_ms=100,
    )

    labels = [r.label for r in player.records]
    assert any(lbl.startswith("filler:") for lbl in labels), f"no filler in {labels}"
    assert any(lbl.startswith("chunk-") for lbl in labels), f"no answer chunk in {labels}"
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[FILLER] decision=selected" in m for m in msgs), msgs
    assert any(f"[FILLER] playing {clip.id}" in m for m in msgs), msgs


async def test_filler_skipped_when_first_token_fast(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """If the LLM responds before the latency threshold, the filler must
    never even be considered (no policy.decide call, no playback record)."""
    caplog.set_level(logging.INFO)
    clip = _make_clip()
    library = FillerLibrary([clip])
    policy = FillerPolicy(library, min_expected_latency_ms=500, global_cooldown_sec=0)
    pre = _make_prerendered(clip.id)
    ollama = _SlowOllama(["はい。"], delay_sec=0.0)
    tts = _SpyTTSClient()
    player = InterruptibleMemoryAudioPlayer()

    await run_turn(
        "hi",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=player,
        log=logging.getLogger("test_filler.skipped"),
        filler_policy=policy,
        prerendered_fillers=pre,
        filler_min_latency_ms=500,
    )

    labels = [r.label for r in player.records]
    assert not any(lbl.startswith("filler:") for lbl in labels), f"unexpected filler in {labels}"
    msgs = [r.getMessage() for r in caplog.records]
    assert not any("[FILLER] decision" in m for m in msgs), msgs


async def test_filler_disabled_when_no_prerender(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``prerendered_fillers=None`` must short-circuit the entire filler
    path so the slow-path timeout never fires either."""
    caplog.set_level(logging.INFO)
    ollama = _SlowOllama(["はい。"], delay_sec=0.4)
    tts = _SpyTTSClient()
    player = InterruptibleMemoryAudioPlayer()

    await run_turn(
        "hi",
        ollama=ollama,
        tts=tts,
        chunker=_make_chunker(),
        player=player,
        log=logging.getLogger("test_filler.disabled"),
        filler_policy=None,
        prerendered_fillers=None,
        filler_min_latency_ms=100,
    )

    labels = [r.label for r in player.records]
    assert not any(lbl.startswith("filler:") for lbl in labels), labels
    msgs = [r.getMessage() for r in caplog.records]
    assert not any("[FILLER]" in m for m in msgs), msgs


async def test_filler_respects_global_cooldown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two consecutive slow turns must produce exactly one filler — the
    cooldown blocks the second from re-using the same clip."""
    caplog.set_level(logging.INFO)
    clip = _make_clip()
    library = FillerLibrary([clip])
    # Cooldown long enough that the second turn is definitely inside the window.
    policy = FillerPolicy(library, min_expected_latency_ms=100, global_cooldown_sec=60)
    pre = _make_prerendered(clip.id)
    tts = _SpyTTSClient()
    player = InterruptibleMemoryAudioPlayer()

    for i in range(2):
        await run_turn(
            f"hi {i}",
            ollama=_SlowOllama(["返事。"], delay_sec=0.3),
            tts=tts,
            chunker=_make_chunker(),
            player=player,
            log=logging.getLogger(f"test_filler.cooldown.{i}"),
            filler_policy=policy,
            prerendered_fillers=pre,
            filler_min_latency_ms=100,
        )

    filler_labels = [r.label for r in player.records if r.label.startswith("filler:")]
    assert len(filler_labels) == 1, f"expected exactly one filler across 2 turns, got {filler_labels}"
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[FILLER] decision=selected" in m for m in msgs), msgs
    assert any("[FILLER] decision=global_cooldown" in m for m in msgs), msgs
