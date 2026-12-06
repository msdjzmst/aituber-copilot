"""Unit tests for ``prerender_fillers`` and ``PrerenderedFillers``.

Verifies the filler pre-render path is graceful under per-clip failure,
treats 0-byte responses as skip-don't-store, propagates CancelledError, and
emits the request_id namespace expected by router-side bookkeeping.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from aituber.filler.library import FillerClip, FillerLibrary
from aituber.filler.prerender import PrerenderedFillers, prerender_fillers
from aituber.tts.base import TTSRequest


def _clip(clip_id: str) -> FillerClip:
    return FillerClip(
        id=clip_id,
        text=f"text-{clip_id}",
        audio_path=f"x/{clip_id}.wav",
        duration_ms=600,
        category="normal",
        valid_actions={"general_talk"},
        valid_modes={"assist"},
        cooldown_sec=60,
        max_uses_per_stream=5,
    )


def _library(*clip_ids: str) -> FillerLibrary:
    return FillerLibrary([_clip(cid) for cid in clip_ids])


class _SpyRouter:
    """TTSRouter-shaped stub that maps clip id (via request_id) to behavior.

    fail_ids → raise RuntimeError; empty_ids → yield zero chunks; everything
    else yields three small chunks. The request_id contract that
    ``prerender_fillers`` uses (`"filler:<clip_id>"`) is the spy's lookup key.
    """

    name = "spy"

    def __init__(
        self,
        *,
        fail_ids: set[str] | None = None,
        empty_ids: set[str] | None = None,
        cancel_ids: set[str] | None = None,
    ) -> None:
        self.fail_ids = fail_ids or set()
        self.empty_ids = empty_ids or set()
        self.cancel_ids = cancel_ids or set()
        self.last_used_client_name = "spy_engine"
        self.calls: list[TTSRequest] = []

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        self.calls.append(req)
        rid = (req.request_id or "").removeprefix("filler:")
        if rid in self.fail_ids:
            raise RuntimeError(f"engine dead for {rid}")
        if rid in self.cancel_ids:
            raise asyncio.CancelledError()
        if rid in self.empty_ids:
            return
        for _ in range(3):
            yield b"chunk"


async def test_prerender_all_clips_succeed() -> None:
    lib = _library("a", "b", "c", "d", "e")
    router = _SpyRouter()

    pre = await prerender_fillers(lib, router)

    assert len(pre) == 5
    for cid in ("a", "b", "c", "d", "e"):
        assert pre.has(cid)
        bytes_list = pre.get(cid)
        assert bytes_list is not None and len(bytes_list) == 3
    assert pre.total_bytes() == 5 * 3 * len(b"chunk")
    assert len(router.calls) == 5


async def test_prerender_skips_failed_clip(caplog: pytest.LogCaptureFixture) -> None:
    lib = _library("a", "broken", "c")
    router = _SpyRouter(fail_ids={"broken"})
    caplog.set_level(logging.WARNING, logger="aituber.filler.prerender")

    pre = await prerender_fillers(lib, router)

    assert len(pre) == 2
    assert pre.has("a")
    assert pre.has("c")
    assert not pre.has("broken")
    msgs = [r.getMessage() for r in caplog.records]
    assert any("broken" in m and "engine dead" in m for m in msgs), msgs


async def test_prerender_skips_zero_byte_clip(caplog: pytest.LogCaptureFixture) -> None:
    lib = _library("a", "silent")
    router = _SpyRouter(empty_ids={"silent"})
    caplog.set_level(logging.WARNING, logger="aituber.filler.prerender")

    pre = await prerender_fillers(lib, router)

    assert len(pre) == 1
    assert pre.has("a")
    assert not pre.has("silent")
    msgs = [r.getMessage() for r in caplog.records]
    assert any("silent" in m and "0 bytes" in m for m in msgs), msgs


async def test_prerender_all_failed_returns_empty() -> None:
    lib = _library("a", "b")
    router = _SpyRouter(fail_ids={"a", "b"})

    pre = await prerender_fillers(lib, router)

    assert len(pre) == 0
    assert pre.total_bytes() == 0
    assert pre.get("a") is None


async def test_prerender_logs_summary_with_used_engine(
    caplog: pytest.LogCaptureFixture,
) -> None:
    lib = _library("a", "b")
    router = _SpyRouter()
    caplog.set_level(logging.INFO, logger="aituber.filler.prerender")

    await prerender_fillers(lib, router)

    msgs = [r.getMessage() for r in caplog.records]
    summary = next((m for m in msgs if "pre-rendered" in m), None)
    assert summary is not None, msgs
    assert "2/2 clips" in summary
    assert "used=spy_engine" in summary


async def test_prerender_request_id_includes_clip_id() -> None:
    """The router contract: ``request_id == "filler:<clip_id>"``. This lets
    the router (or its underlying clients) tag logs/metrics by clip id."""
    lib = _library("normal_thinking_001", "screen_check_001")
    router = _SpyRouter()

    await prerender_fillers(lib, router)

    rids = [c.request_id for c in router.calls]
    assert rids == ["filler:normal_thinking_001", "filler:screen_check_001"]


async def test_prerender_propagates_cancelled_error() -> None:
    """User Ctrl+C / parent task cancellation must bubble up immediately,
    not be caught and treated as a per-clip failure."""
    lib = _library("a", "b")
    router = _SpyRouter(cancel_ids={"a"})

    with pytest.raises(asyncio.CancelledError):
        await prerender_fillers(lib, router)
