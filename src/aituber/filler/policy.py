from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from .library import FillerClip, FillerLibrary


@dataclass(slots=True)
class FillerUsage:
    last_used_at: datetime | None = None
    use_count: int = 0


@dataclass(slots=True)
class FillerDecision:
    should_play: bool
    clip: FillerClip | None
    reason: str


class FillerPolicy:
    def __init__(
        self,
        library: FillerLibrary,
        *,
        min_expected_latency_ms: int = 700,
        global_cooldown_sec: int = 20,
    ) -> None:
        self.library = library
        self.min_expected_latency_ms = min_expected_latency_ms
        self.global_cooldown_sec = global_cooldown_sec
        self.usage: dict[str, FillerUsage] = {}
        self.last_any_used_at: datetime | None = None

    def decide(
        self,
        *,
        action: str,
        comedy_mode: str,
        expected_latency_ms: int,
        answer_first_chunk_ready: bool,
        state: str,
        now: datetime | None = None,
    ) -> FillerDecision:
        now = now or datetime.now(timezone.utc)
        if answer_first_chunk_ready:
            return FillerDecision(False, None, "answer_already_ready")
        if state in {"comment_reading", "interrupted", "ai_speaking"}:
            return FillerDecision(False, None, "bad_state")
        if expected_latency_ms < self.min_expected_latency_ms:
            return FillerDecision(False, None, "latency_too_low")
        if self.last_any_used_at is not None:
            if (now - self.last_any_used_at).total_seconds() < self.global_cooldown_sec:
                return FillerDecision(False, None, "global_cooldown")

        candidates = self.library.candidates(action=action, mode=comedy_mode)
        candidates = [c for c in candidates if self._clip_available(c, now)]
        if not candidates:
            return FillerDecision(False, None, "no_available_clip")

        # Prefer category-matching deterministic order for predictable tests and operation.
        clip = sorted(candidates, key=lambda c: (c.category != self._preferred_category(action), c.duration_ms))[0]
        return FillerDecision(True, clip, "selected")

    def record_used(self, clip: FillerClip, *, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        usage = self.usage.setdefault(clip.id, FillerUsage())
        usage.last_used_at = now
        usage.use_count += 1
        self.last_any_used_at = now

    def note_interrupt(self, *, now: datetime | None = None) -> None:
        """Mark a host-initiated interrupt as 'we just consumed filler bandwidth'
        so the existing global_cooldown_sec applies before idle filler can fire
        again. Prevents a pop-pop pattern where filler plays right after a hard
        cancel."""
        self.last_any_used_at = now or datetime.now(timezone.utc)

    def _clip_available(self, clip: FillerClip, now: datetime) -> bool:
        usage = self.usage.get(clip.id)
        if usage is None:
            return True
        if usage.use_count >= clip.max_uses_per_stream:
            return False
        if usage.last_used_at is not None:
            if (now - usage.last_used_at).total_seconds() < clip.cooldown_sec:
                return False
        return True

    @staticmethod
    def _preferred_category(action: str) -> str:
        if action.startswith("screen"):
            return "screen"
        if action.startswith("comment"):
            return "comment"
        return "normal"
