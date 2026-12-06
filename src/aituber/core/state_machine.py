from __future__ import annotations

from enum import Enum


class AppState(str, Enum):
    IDLE = "idle"
    COMMENT_READING = "comment_reading"
    HOST_TALK_TO_AI = "host_talk_to_ai"
    AI_THINKING = "ai_thinking"
    AI_SPEAKING = "ai_speaking"
    INTERRUPTED = "interrupted"
    COOLDOWN = "cooldown"


class InvalidStateTransition(RuntimeError):
    pass


class StateMachine:
    def __init__(self) -> None:
        self.state = AppState.IDLE

    def can_read_comment(self) -> bool:
        return self.state in {AppState.IDLE, AppState.COOLDOWN}

    def can_start_host_talk(self) -> bool:
        return self.state in {
            AppState.IDLE,
            AppState.COOLDOWN,
            AppState.AI_SPEAKING,
            AppState.COMMENT_READING,
        }

    def start_comment_reading(self) -> None:
        if not self.can_read_comment():
            raise InvalidStateTransition(f"cannot read comment from {self.state}")
        self.state = AppState.COMMENT_READING

    def start_host_talk(self) -> None:
        if not self.can_start_host_talk():
            raise InvalidStateTransition(f"cannot start host talk from {self.state}")
        self.state = AppState.HOST_TALK_TO_AI

    def start_thinking(self) -> None:
        if self.state not in {AppState.HOST_TALK_TO_AI, AppState.IDLE, AppState.COOLDOWN}:
            raise InvalidStateTransition(f"cannot start thinking from {self.state}")
        self.state = AppState.AI_THINKING

    def start_ai_speaking(self) -> None:
        if self.state not in {AppState.AI_THINKING, AppState.COMMENT_READING, AppState.IDLE, AppState.COOLDOWN}:
            raise InvalidStateTransition(f"cannot start ai speaking from {self.state}")
        self.state = AppState.AI_SPEAKING

    def interrupt(self) -> None:
        self.state = AppState.INTERRUPTED

    def finish(self) -> None:
        self.state = AppState.COOLDOWN

    def idle(self) -> None:
        self.state = AppState.IDLE
