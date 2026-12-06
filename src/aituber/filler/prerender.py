"""Render every filler clip's text once at startup so playback during a turn
incurs zero TTS latency.

Memory cost: ~5 clips × ~50 KB ≈ 250 KB; trivial on a 128 GB workstation.
Per-clip failures are non-fatal — callers should treat an empty result as
'filler disabled' and continue without it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Protocol

from aituber.filler.library import FillerLibrary
from aituber.tts.base import TTSRequest

log = logging.getLogger(__name__)


class _SynthesizesText(Protocol):
    """Minimal subset of ``TTSClient`` / ``TTSRouter`` that prerender needs."""

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        ...


class PrerenderedFillers:
    """Read-only lookup of filler bytes keyed by clip id.

    An empty instance means every clip's pre-render failed; callers treat this
    as a signal to disable the filler feature for the session.
    """

    def __init__(self) -> None:
        self._by_id: dict[str, list[bytes]] = {}

    def get(self, clip_id: str) -> list[bytes] | None:
        return self._by_id.get(clip_id)

    def has(self, clip_id: str) -> bool:
        return clip_id in self._by_id

    def __len__(self) -> int:
        return len(self._by_id)

    def total_bytes(self) -> int:
        return sum(sum(len(b) for b in cks) for cks in self._by_id.values())


async def prerender_fillers(
    library: FillerLibrary,
    router: _SynthesizesText,
    *,
    extra: dict[str, float] | None = None,
) -> PrerenderedFillers:
    """Synthesize every clip's text. Per-clip failures (exception or 0 bytes)
    are logged WARN and the clip is skipped — callers must check ``has(id)``
    before pulling bytes for playback.
    """
    out = PrerenderedFillers()
    extra_dict = dict(extra or {})
    t0 = time.monotonic()
    for clip in library.clips:
        try:
            chunks: list[bytes] = []
            async for ck in router.synthesize_stream(
                TTSRequest(
                    text=clip.text,
                    extra=dict(extra_dict),
                    request_id=f"filler:{clip.id}",
                )
            ):
                chunks.append(ck)
            if chunks and sum(len(c) for c in chunks) > 0:
                out._by_id[clip.id] = chunks
            else:
                log.warning("[WARN] Filler pre-render: %s returned 0 bytes", clip.id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — per-clip failure is non-fatal
            log.warning(
                "[WARN] Filler pre-render: %s failed: %s",
                clip.id,
                str(exc) or "(no message)",
            )
    used = (
        getattr(router, "last_used_client_name", None)
        or getattr(router, "name", "tts")
    )
    log.info(
        "[INFO] Filler: pre-rendered %d/%d clips (%dKB total, used=%s, %dms)",
        len(out),
        len(library.clips),
        out.total_bytes() // 1024,
        used,
        (time.monotonic() - t0) * 1000,
    )
    return out
