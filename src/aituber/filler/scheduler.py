from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass

from aituber.audio.player import AudioPlayer
from aituber.tts.base import TTSRequest
from aituber.tts.router import TTSRouter

from .policy import FillerDecision, FillerPolicy


@dataclass(slots=True)
class SchedulerConfig:
    answer_gap_ms: int = 100


class SpeechScheduler:
    """Serializes filler and answer playback to avoid overlap."""

    def __init__(
        self,
        *,
        player: AudioPlayer,
        tts_router: TTSRouter,
        filler_policy: FillerPolicy | None = None,
        config: SchedulerConfig | None = None,
    ) -> None:
        self.player = player
        self.tts_router = tts_router
        self.filler_policy = filler_policy
        self.config = config or SchedulerConfig()
        self._filler_task: asyncio.Task[None] | None = None
        self._answer_lock = asyncio.Lock()
        self._interrupted = asyncio.Event()

    async def maybe_play_filler(self, decision: FillerDecision) -> None:
        if not decision.should_play or decision.clip is None:
            return
        clip = decision.clip
        if self.filler_policy:
            self.filler_policy.record_used(clip)

        async def filler_chunks() -> AsyncIterator[bytes]:
            # In production this should stream clip.audio_path. Tests do not need files.
            payload = f"FILLER:{clip.id}:{clip.text}".encode("utf-8")
            yield payload
            await asyncio.sleep(clip.duration_ms / 1000)

        self._filler_task = asyncio.create_task(self.player.play_stream(filler_chunks(), label=f"filler:{clip.id}"))

    async def play_answer_text(self, text: str, *, label: str = "answer") -> None:
        async def answer_chunks() -> AsyncIterator[bytes]:
            async for chunk in self.tts_router.synthesize_stream(TTSRequest(text=text, request_id=label)):
                yield chunk
        await self.play_answer_stream(answer_chunks(), label=label)

    async def play_answer_stream(self, chunks: AsyncIterator[bytes], *, label: str = "answer") -> None:
        async with self._answer_lock:
            if self._filler_task and not self._filler_task.done():
                try:
                    await self._filler_task
                except asyncio.CancelledError:
                    pass
                if not self._interrupted.is_set():
                    await asyncio.sleep(self.config.answer_gap_ms / 1000)
            if self._interrupted.is_set():
                return
            await self.player.play_stream(chunks, label=label)

    async def interrupt(self, reason: str = "interrupt") -> None:
        self._interrupted.set()
        if self._filler_task and not self._filler_task.done():
            self._filler_task.cancel()
            try:
                await self._filler_task
            except asyncio.CancelledError:
                pass
        await self.player.stop_now(reason)

    def reset_interrupt(self) -> None:
        self._interrupted.clear()
