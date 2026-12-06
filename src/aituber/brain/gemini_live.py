from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(slots=True)
class GeminiLiveConfig:
    model: str = "gemini-3.1-flash-live-preview"
    thinking_level: str = "minimal"
    output_mode: str = "auto"  # direct_text | output_transcription | fallback_text


class GeminiLiveClient:
    """Gemini Live adapter skeleton.

    The implementation is intentionally isolated because Live API surface changes
    across preview models. This class documents the production contract and can
    be completed using google-genai once credentials are configured.
    """

    def __init__(self, config: GeminiLiveConfig | None = None) -> None:
        self.config = config or GeminiLiveConfig()
        self.connected = False

    async def connect(self) -> None:
        # Production: google.genai Client.aio.live.connect(...)
        self.connected = True

    async def close(self) -> None:
        self.connected = False

    async def stream_text_response(self, prompt: str) -> AsyncIterator[str]:
        raise NotImplementedError(
            "Gemini Live production adapter is a stub in this ZIP. "
            "Use OllamaClient fallback or implement google-genai live receive parsing here."
        )
