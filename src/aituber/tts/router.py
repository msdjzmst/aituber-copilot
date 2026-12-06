from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator

from aituber.audio.player import is_playable_pcm_wav

from .base import TTSClient, TTSRequest

log = logging.getLogger(__name__)


class TTSRouter:
    """Routes a TTS request to the primary client, falling back to alternates.

    Failure semantics: a client fails if it raises any non-CancelledError
    exception, or yields zero total bytes. CancelledError propagates immediately
    (the user interrupted; never silently swap to fallback).

    Buffering: each client's stream is fully consumed before any byte is
    forwarded to the caller. This trades single-sentence first-byte latency
    for guaranteed atomicity — a half-played sentence followed by a fallback
    retry would replay the same text. demo.py is already buffered at the
    chunker boundary so this matches actual playback behavior.
    """

    name = "router"

    def __init__(self, primary: TTSClient, fallbacks: list[TTSClient] | None = None) -> None:
        self.primary = primary
        self.fallbacks = fallbacks or []
        self.last_used_client_name: str | None = None

    async def warmup(self) -> None:
        """Try every client; succeed if at least one is reachable."""
        ok: list[str] = []
        for client in [self.primary, *self.fallbacks]:
            try:
                await client.warmup()
                ok.append(client.name)
            except Exception as exc:  # noqa: BLE001 — startup probe, surface and continue
                log.warning("[WARN] TTS %s warmup failed: %s", client.name, str(exc) or "(no message)")
        if not ok:
            raise RuntimeError("All TTS clients failed warmup")
        log.info("[INFO] TTS router warmup OK: clients=%s", ok)

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        clients = [self.primary, *self.fallbacks]
        last_error: Exception | None = None
        for idx, client in enumerate(clients):
            buffered: list[bytes] = []
            total_bytes = 0
            next_name = clients[idx + 1].name if idx + 1 < len(clients) else None
            try:
                async for chunk in client.synthesize_stream(req):
                    buffered.append(chunk)
                    total_bytes += len(chunk)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — fallback path, log and continue
                last_error = exc
                log.warning(
                    "[WARN] TTS %s failed: %s%s",
                    client.name,
                    str(exc) or "(no message)",
                    f", falling back to {next_name}" if next_name else "",
                )
                continue
            if total_bytes == 0:
                log.warning(
                    "[WARN] TTS %s returned 0 bytes%s",
                    client.name,
                    f", falling back to {next_name}" if next_name else "",
                )
                last_error = RuntimeError(f"{client.name} returned 0 bytes")
                continue
            joined = b"".join(buffered)
            if not is_playable_pcm_wav(joined):
                log.warning(
                    "[WARN] TTS %s returned non-PCM audio%s",
                    client.name,
                    f", falling back to {next_name}" if next_name else "",
                )
                last_error = RuntimeError(f"{client.name} returned non-PCM audio")
                continue
            self.last_used_client_name = client.name
            for b in buffered:
                yield b
            return
        raise RuntimeError(f"All TTS clients failed: {last_error}")
