from __future__ import annotations

from collections.abc import Callable

from .commands import Command


class HotkeyController:
    """Portable placeholder.

    macOS production options: pynput, rumps menu, or external Stream Deck/foot
    pedal sending non-conflicting keys. This class keeps command dispatch pure.
    """

    def __init__(self) -> None:
        self.handlers: dict[Command, Callable[[], None]] = {}

    def on(self, command: Command, handler: Callable[[], None]) -> None:
        self.handlers[command] = handler

    def trigger(self, command: Command) -> None:
        if command in self.handlers:
            self.handlers[command]()
