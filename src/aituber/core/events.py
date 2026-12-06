from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class EventType(str, Enum):
    HOST_SPEECH_START = "host_speech_start"
    HOST_SPEECH_END = "host_speech_end"
    HOTKEY = "hotkey"
    GEMINI_INPUT_SENT = "gemini_input_sent"
    GEMINI_OUTPUT_TEXT = "gemini_output_text"
    CHUNK_FLUSH = "chunk_flush"
    TTS_REQUEST_START = "tts_request_start"
    TTS_FIRST_AUDIO = "tts_first_audio"
    PLAYBACK_START = "playback_start"
    PLAYBACK_END = "playback_end"
    PLAYBACK_STOP = "playback_stop"
    VAD_INTERRUPT = "vad_interrupt"
    YOUTUBE_COMMENT = "youtube_comment"
    AI_UTTERANCE = "ai_utterance"
    GAME_STATE = "game_state"
    MEMORY_CREATED = "memory_created"
    FILLER_START = "filler_start"
    FILLER_END = "filler_end"
    FILLER_SKIPPED = "filler_skipped"
    ERROR = "error"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class AppEvent:
    type: EventType
    ts: datetime
    stream_id: str
    payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def make(cls, type: EventType, stream_id: str, **payload: Any) -> "AppEvent":
        return cls(type=type, ts=utc_now(), stream_id=stream_id, payload=payload)
