"""Unit tests for `TTSRouter` buffered fallback semantics.

Covers the failure modes the router must handle correctly:
  - exception before any chunk yielded → fallback
  - exception after partial yield → fallback receives caller, primary's
    bytes are NOT delivered to caller (no double-playback)
  - 0 byte response → fallback
  - CancelledError → propagate immediately (never fallback)
  - all clients fail → RuntimeError
  - last_used_client_name correctly tracks which client served the request
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

import pytest

from aituber.tts.base import TTSRequest
from aituber.tts.router import TTSRouter


class _SpyClient:
    """Programmable TTS client stub. Controls what bytes/exceptions to emit
    so router behavior can be tested in isolation from real TTS engines.
    """

    def __init__(
        self,
        name: str,
        *,
        chunks: list[bytes] | None = None,
        raise_on_iter: BaseException | None = None,
        raise_after_chunks: int | None = None,
    ) -> None:
        self.name = name
        self.chunks = chunks if chunks is not None else [b"data"]
        self.raise_on_iter = raise_on_iter
        self.raise_after_chunks = raise_after_chunks
        self.calls = 0
        self.warmup_calls = 0
        self.warmup_raises: BaseException | None = None

    async def warmup(self) -> None:
        self.warmup_calls += 1
        if self.warmup_raises is not None:
            raise self.warmup_raises

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        self.calls += 1
        if self.raise_on_iter is not None and self.raise_after_chunks is None:
            raise self.raise_on_iter
        for i, ck in enumerate(self.chunks):
            if self.raise_after_chunks is not None and i >= self.raise_after_chunks:
                raise self.raise_on_iter or RuntimeError("after chunks")
            yield ck


async def _collect(router: TTSRouter, text: str = "hi") -> list[bytes]:
    out: list[bytes] = []
    async for ck in router.synthesize_stream(TTSRequest(text=text)):
        out.append(ck)
    return out


async def test_primary_success_no_fallback_called() -> None:
    primary = _SpyClient("primary", chunks=[b"abc", b"def"])
    fb = _SpyClient("fb")
    router = TTSRouter(primary, fallbacks=[fb])

    chunks = await _collect(router)

    assert chunks == [b"abc", b"def"]
    assert primary.calls == 1
    assert fb.calls == 0
    assert router.last_used_client_name == "primary"


async def test_primary_exception_before_yield_falls_back() -> None:
    primary = _SpyClient("primary", raise_on_iter=RuntimeError("boom"))
    fb = _SpyClient("fb", chunks=[b"ok"])
    router = TTSRouter(primary, fallbacks=[fb])

    chunks = await _collect(router)

    assert chunks == [b"ok"]
    assert primary.calls == 1
    assert fb.calls == 1
    assert router.last_used_client_name == "fb"


async def test_primary_exception_after_partial_yield_no_duplicate() -> None:
    """Core regression: even when primary yields 1 chunk before raising, the
    caller must only see the fallback's bytes — never the primary's partial
    output (which would manifest as the same sentence playing twice).
    """
    primary = _SpyClient(
        "primary",
        chunks=[b"primary1", b"primary2"],
        raise_on_iter=RuntimeError("mid-stream"),
        raise_after_chunks=1,
    )
    fb = _SpyClient("fb", chunks=[b"fallback_only"])
    router = TTSRouter(primary, fallbacks=[fb])

    chunks = await _collect(router)

    assert chunks == [b"fallback_only"]
    assert b"primary1" not in b"".join(chunks)
    assert router.last_used_client_name == "fb"


async def test_primary_zero_bytes_falls_back() -> None:
    primary = _SpyClient("primary", chunks=[])
    fb = _SpyClient("fb", chunks=[b"real_audio"])
    router = TTSRouter(primary, fallbacks=[fb])

    chunks = await _collect(router)

    assert chunks == [b"real_audio"]
    assert primary.calls == 1
    assert fb.calls == 1
    assert router.last_used_client_name == "fb"


async def test_cancelled_error_propagates_without_fallback() -> None:
    primary = _SpyClient("primary", raise_on_iter=asyncio.CancelledError())
    fb = _SpyClient("fb", chunks=[b"should_not_be_used"])
    router = TTSRouter(primary, fallbacks=[fb])

    with pytest.raises(asyncio.CancelledError):
        await _collect(router)
    assert primary.calls == 1
    assert fb.calls == 0


async def test_all_clients_fail_raises_runtime_error() -> None:
    primary = _SpyClient("primary", raise_on_iter=RuntimeError("boom1"))
    fb1 = _SpyClient("fb1", raise_on_iter=RuntimeError("boom2"))
    fb2 = _SpyClient("fb2", chunks=[])  # 0 byte
    router = TTSRouter(primary, fallbacks=[fb1, fb2])

    with pytest.raises(RuntimeError, match="All TTS clients failed"):
        await _collect(router)
    assert primary.calls == 1
    assert fb1.calls == 1
    assert fb2.calls == 1


async def test_last_used_client_name_updated_across_calls() -> None:
    primary = _SpyClient("primary", chunks=[b"one"])
    fb = _SpyClient("fb", chunks=[b"two"])
    router = TTSRouter(primary, fallbacks=[fb])

    await _collect(router)
    assert router.last_used_client_name == "primary"

    primary.raise_on_iter = RuntimeError("now broken")
    primary.raise_after_chunks = None
    await _collect(router)
    assert router.last_used_client_name == "fb"


async def test_warmup_partial_failure_logs_alive_clients(
    caplog: pytest.LogCaptureFixture,
) -> None:
    primary = _SpyClient("primary")
    primary.warmup_raises = RuntimeError("dead engine")
    fb = _SpyClient("fb")
    router = TTSRouter(primary, fallbacks=[fb])

    with caplog.at_level(logging.INFO, logger="aituber.tts.router"):
        await router.warmup()

    assert primary.warmup_calls == 1
    assert fb.warmup_calls == 1
    msgs = [rec.getMessage() for rec in caplog.records]
    assert any("primary warmup failed" in m for m in msgs)
    assert any("clients=['fb']" in m for m in msgs)


async def test_warmup_all_failure_raises() -> None:
    primary = _SpyClient("primary")
    primary.warmup_raises = RuntimeError("dead1")
    fb = _SpyClient("fb")
    fb.warmup_raises = RuntimeError("dead2")
    router = TTSRouter(primary, fallbacks=[fb])

    with pytest.raises(RuntimeError, match="All TTS clients failed warmup"):
        await router.warmup()
