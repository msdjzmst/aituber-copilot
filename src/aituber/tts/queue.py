from __future__ import annotations

import asyncio
from dataclasses import dataclass

from aituber.audio.player import AudioPlayer
from aituber.core.bus import EventBus
from aituber.core.events import AppEvent, EventType

from .base import TTSRequest
from .router import TTSRouter


@dataclass(slots=True)
class SpeechJob:
    request: TTSRequest
    label: str = "answer"


class CancelableTTSQueue:
    def __init__(self, *, router: TTSRouter, player: AudioPlayer, stream_id: str = "local-test", bus: EventBus | None = None) -> None:
        self.router = router
        self.player = player
        self.stream_id = stream_id
        self.bus = bus or EventBus()
        self._queue: asyncio.Queue[SpeechJob] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self._current: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run())

    async def enqueue(self, job: SpeechJob) -> None:
        await self._queue.put(job)

    async def cancel_all(self, reason: str = "cancel_all") -> None:
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except asyncio.QueueEmpty:
                break
        if self._current and not self._current.done():
            self._current.cancel()
            try:
                await self._current
            except asyncio.CancelledError:
                pass
        await self.player.stop_now(reason)

    async def close(self) -> None:
        await self.cancel_all("close")
        if self._worker and not self._worker.done():
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while True:
            job = await self._queue.get()
            self._current = asyncio.create_task(self._play_job(job))
            try:
                await self._current
            finally:
                self._queue.task_done()
                self._current = None

    async def _play_job(self, job: SpeechJob) -> None:
        await self.bus.publish(AppEvent.make(EventType.TTS_REQUEST_START, self.stream_id, text=job.request.text, label=job.label))
        first = True

        async def chunks():
            nonlocal first
            async for chunk in self.router.synthesize_stream(job.request):
                if first:
                    first = False
                    await self.bus.publish(AppEvent.make(EventType.TTS_FIRST_AUDIO, self.stream_id, label=job.label))
                yield chunk

        await self.player.play_stream(chunks(), label=job.label)
