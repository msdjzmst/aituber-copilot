"""Host interrupt must reach a screen comment without YouTube, then the next
utterance must be allowed to play. play_stream itself must not clear the stop.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
import sys
import types
from collections.abc import AsyncIterator

import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer, RealtimeSoundDevicePlayer
from aituber.core.bus import EventBus
from aituber.core.events import AppEvent, EventType
from aituber.demo import _main_loop, run_turn
from aituber.tts.base import TTSRequest
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker


_LOG = logging.getLogger("test.interrupt.recovery")


class _Screen:
    async def capture_jpeg_async(self) -> bytes:
        return b"\xff\xd8fake"


class _BlockedVision:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = False

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        yield "unused"


class _OneLine:
    def __init__(self, text: str) -> None:
        self._text = text

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        yield self._text


class _WavTTS:
    name = "wav"

    def __init__(self, pcm: bytes) -> None:
        self._wav = _wav(pcm)

    async def synthesize_stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        yield self._wav

    async def warmup(self) -> None:
        return None


class _FakeStream:
    instances: list["_FakeStream"] = []

    def __init__(self, **kwargs: object) -> None:
        self.writes: list[bytes] = []
        self.closed = False
        self.aborted = False
        _FakeStream.instances.append(self)

    def start(self) -> None:
        return None

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    def abort(self) -> None:
        self.aborted = True

    def stop(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


def _wav(pcm: bytes) -> bytes:
    channels = 1
    rate = 24000
    bits = 16
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVE"
        + b"fmt "
        + struct.pack("<I", 16)
        + struct.pack("<HHIIHH", 1, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )


async def test_vision_only_vad_interrupt_cancels_screen_comment(monkeypatch: pytest.MonkeyPatch) -> None:
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()
    vision = _BlockedVision()
    eof_gate = asyncio.Event()
    loop = asyncio.get_running_loop()
    lines = [":vision"]

    def _input(_prompt: str) -> str:
        if lines:
            return lines.pop(0)
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), loop).result()
        raise EOFError

    monkeypatch.setattr("builtins.input", _input)
    main_task = asyncio.create_task(
        _main_loop(
            ollama=_OneLine("unused"),
            tts=_WavTTS(b"\x00\x00"),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            screen=_Screen(),  # type: ignore[arg-type]
            vision_llm=vision,  # type: ignore[arg-type]
        )
    )
    try:
        await asyncio.wait_for(vision.started.wait(), timeout=2)
        await bus.publish(AppEvent.make(EventType.VAD_INTERRUPT, "test"))
        for _ in range(50):
            if vision.cancelled:
                break
            await asyncio.sleep(0.02)
        assert vision.cancelled, "screen comment kept running after VAD_INTERRUPT without YouTube"
    finally:
        eof_gate.set()
        main_task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await main_task
        await player.close()


async def test_next_utterance_after_stop_plays_on_real_player(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The utterance that takes the device calls reset once. play_stream does not."""
    _FakeStream.instances = []
    module = types.ModuleType("sounddevice")
    module.RawOutputStream = _FakeStream  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sounddevice", module)

    pcm = b"\x11\x00\x22\x00"
    player = RealtimeSoundDevicePlayer(stream_id="test")
    await player.stop_now("vad_interrupt_vision")

    async def aborted() -> AsyncIterator[bytes]:
        yield _wav(b"\x01\x00")

    await player.play_stream(aborted(), label="leftover")
    assert _FakeStream.instances == []

    await run_turn(
        "hi",
        ollama=_OneLine("こんにちは。"),
        tts=_WavTTS(pcm),
        chunker=JapaneseResponseChunker(ChunkerConfig()),
        player=player,
        log=_LOG,
    )

    assert _FakeStream.instances, "next utterance never opened the device"
    assert b"".join(_FakeStream.instances[-1].writes) == pcm
