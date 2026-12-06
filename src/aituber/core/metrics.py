from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any


@dataclass(slots=True)
class MetricEvent:
    name: str
    t: float
    payload: dict[str, Any] = field(default_factory=dict)


class Metrics:
    """In-memory metric recorder used during development and tests."""

    def __init__(self) -> None:
        self.events: list[MetricEvent] = []

    def mark(self, name: str, **payload: Any) -> None:
        self.events.append(MetricEvent(name=name, t=perf_counter(), payload=payload))

    def last(self, name: str) -> MetricEvent | None:
        for event in reversed(self.events):
            if event.name == name:
                return event
        return None

    def duration(self, start: str, end: str) -> float | None:
        s = self.last(start)
        e = self.last(end)
        if s is None or e is None:
            return None
        return e.t - s.t
