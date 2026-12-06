from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol


class BrainClient(Protocol):
    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]: ...
