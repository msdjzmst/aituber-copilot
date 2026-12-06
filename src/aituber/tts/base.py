from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(slots=True)
class TTSRequest:
    """Provider-neutral TTS request.

    The system intentionally keeps this small. Provider-specific options go into
    `extra` so VOICEVOX/AivisSpeech/COEIROINK/Aivis Cloud can evolve without
    changing the rest of the realtime pipeline.
    """

    text: str
    emotion: str = "normal"
    pace: str = "normal"
    request_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class TTSClient(Protocol):
    name: str

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        """Return an interruptible async stream of audio bytes.

        Implementations may return a true streaming response, or a full WAV/MP3
        split into chunks. The caller must be able to cancel the async iterator.
        """
        ...

    async def warmup(self) -> None:
        ...
