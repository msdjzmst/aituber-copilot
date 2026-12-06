from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .events import AppEvent


class EventBus:
    """Non-blocking pub/sub bus for telemetry and loose coupling.

    Realtime paths should never be blocked by slow subscribers. If a subscriber
    queue is full, events are dropped for that subscriber.
    """

    def __init__(self, *, queue_size: int = 1000) -> None:
        self._queue_size = queue_size
        self._subscribers: list[asyncio.Queue[AppEvent]] = []
        self.dropped_events = 0

    def subscribe(self) -> asyncio.Queue[AppEvent]:
        q: asyncio.Queue[AppEvent] = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[AppEvent]) -> None:
        try:
            self._subscribers.remove(q)
        except ValueError:
            pass

    async def publish(self, event: AppEvent) -> None:
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                self.dropped_events += 1

    async def events(self) -> AsyncIterator[AppEvent]:
        q = self.subscribe()
        try:
            while True:
                yield await q.get()
        finally:
            self.unsubscribe(q)
