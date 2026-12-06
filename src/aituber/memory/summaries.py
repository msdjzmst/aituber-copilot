from __future__ import annotations


class StreamSummaryBuilder:
    def build_short_summary(self, events: list[str]) -> str:
        # Placeholder: in production, use local LLM or Gemini after stream ends.
        joined = " / ".join(e for e in events[:5] if e)
        return joined[:500]
