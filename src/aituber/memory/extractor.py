from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class ExtractedMemoryCandidate:
    type: str
    title: str
    summary: str
    callback_line: str | None
    salience: float


class RuleBasedMemoryExtractor:
    """Conservative extractor for early MVP.

    It avoids hallucinating memories. Only explicit host reactions or repeated
    phrases should be promoted by production code.
    """

    def extract_from_event_text(self, text: str) -> ExtractedMemoryCandidate | None:
        if not text:
            return None
        if "罠" in text or "落下" in text or "当たって" in text:
            return ExtractedMemoryCandidate(
                type="possible_running_gag",
                title=text[:20],
                summary=f"配信中に印象的な流れとして出た発言: {text}",
                callback_line=None,
                salience=0.6,
            )
        return None
