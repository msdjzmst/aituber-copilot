"""Phase 2.2: TTS fallback integration tests.

Verifies that ``run_turn`` works when wired to a ``TTSRouter`` (vs single
TTSClient), that fallback engages when primary fails, and that
``_check_tts_router`` tolerates partial-failure warmup.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.demo import _check_tts_router, run_turn
from aituber.tts.base import TTSRequest
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker
from aituber.tts.router import TTSRouter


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


def _pcm_wav() -> bytes:
    import struct

    pcm = b"\x00\x00"
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVEfmt "
        + struct.pack("<I", 16)
        + struct.pack("<HHIIHH", 1, 1, 24000, 48000, 2, 16)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )


class _SpyClient:
    """TTS client stub for router integration. Records every synth request."""

    def __init__(
        self,
        name: str,
        *,
        chunks: list[bytes] | None = None,
        raise_on_iter: BaseException | None = None,
    ) -> None:
        self.name = name
        self.chunks = chunks if chunks is not None else [b"\x00\x00"]
        self.raise_on_iter = raise_on_iter
        self.requests: list[str] = []
        self.warmup_calls = 0
        self.warmup_raises: BaseException | None = None

    async def warmup(self) -> None:
        self.warmup_calls += 1
        if self.warmup_raises is not None:
            raise self.warmup_raises

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        self.requests.append(req.text)
        if self.raise_on_iter is not None:
            raise self.raise_on_iter
        for ck in self.chunks:
            yield ck


def _make_chunker() -> JapaneseResponseChunker:
    return JapaneseResponseChunker(ChunkerConfig())


async def test_run_turn_uses_primary_when_healthy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    primary = _SpyClient("primary_engine", chunks=[_pcm_wav()])
    fb = _SpyClient("backup_engine")
    router = TTSRouter(primary, fallbacks=[fb])
    ollama = _FakeOllama(["こん", "にちは。"])

    await run_turn(
        "hi",
        ollama=ollama,
        tts=router,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_tts_fallback.healthy"),
    )

    assert primary.requests, "primary should receive the synthesis request"
    assert fb.requests == [], "fallback should not be touched on healthy primary"
    assert router.last_used_client_name == "primary_engine"
    msgs = [r.getMessage() for r in caplog.records]
    assert any("[TTS] primary_engine synth" in m for m in msgs), msgs


async def test_run_turn_falls_back_when_primary_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    primary = _SpyClient("primary_engine", raise_on_iter=RuntimeError("engine dead"))
    fb = _SpyClient("backup_engine", chunks=[_pcm_wav()])
    router = TTSRouter(primary, fallbacks=[fb])
    ollama = _FakeOllama(["こん", "にちは。"])

    await run_turn(
        "hi",
        ollama=ollama,
        tts=router,
        chunker=_make_chunker(),
        player=InterruptibleMemoryAudioPlayer(),
        log=logging.getLogger("test_tts_fallback.fallback"),
    )

    assert primary.requests, "primary must be tried first"
    assert fb.requests, "fallback must be invoked after primary failed"
    assert fb.requests == primary.requests, (
        "fallback must receive the same text as primary so the user hears the full reply"
    )
    assert router.last_used_client_name == "backup_engine"
    msgs = [r.getMessage() for r in caplog.records]
    assert any(
        "[WARN] TTS primary_engine failed" in m and "engine dead" in m
        for m in msgs
    ), msgs
    assert any("[TTS] backup_engine synth" in m for m in msgs), msgs


async def test_check_tts_router_continues_on_partial_warmup_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One dead engine must not abort startup as long as another succeeds —
    this is exactly why a dummy client lives at the end of fallback_order.
    """
    caplog.set_level(logging.INFO)
    primary = _SpyClient("primary_engine")
    primary.warmup_raises = RuntimeError("aivis is down")
    fb = _SpyClient("backup_engine")
    router = TTSRouter(primary, fallbacks=[fb])

    await _check_tts_router(router)  # must not raise

    assert primary.warmup_calls == 1
    assert fb.warmup_calls == 1
    msgs = [r.getMessage() for r in caplog.records]
    assert any(
        "primary_engine warmup failed" in m and "aivis is down" in m for m in msgs
    ), msgs
    assert any("clients=['backup_engine']" in m for m in msgs), msgs
