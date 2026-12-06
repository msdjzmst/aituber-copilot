from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator

from .base import TTSRequest


def _silence_wav() -> bytes:
    """One silent 16-bit sample. The player can open this and end playback."""
    pcm = b"\x00\x00"
    channels = 1
    rate = 24000
    bits = 16
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", 16)
        + struct.pack(
            "<HHIIHH",
            1,
            channels,
            rate,
            rate * channels * bits // 8,
            channels * bits // 8,
            bits,
        )
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )


class DummyTTSClient:
    name = "dummy"

    def __init__(self, *, chunk_count: int = 8, delay_sec: float = 0.005) -> None:
        self.chunk_count = chunk_count
        self.delay_sec = delay_sec

    async def warmup(self) -> None:
        return None

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        # The first chunk is the silence. Later chunks keep the old timing
        # (callers cancel mid-stream) without appending a second WAV.
        _ = req
        wav = _silence_wav()
        count = max(self.chunk_count, 1)
        for i in range(count):
            await asyncio.sleep(self.delay_sec)
            yield wav if i == 0 else b""
