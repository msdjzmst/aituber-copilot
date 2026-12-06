from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .base import TTSRequest


class DummyTTSClient:
    name = "dummy"

    def __init__(self, *, chunk_count: int = 8, delay_sec: float = 0.005) -> None:
        self.chunk_count = chunk_count
        self.delay_sec = delay_sec

    async def warmup(self) -> None:
        return None

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        payload = (req.text or "dummy").encode("utf-8")
        for i in range(self.chunk_count):
            await asyncio.sleep(self.delay_sec)
            yield payload + f"#{i}".encode()
