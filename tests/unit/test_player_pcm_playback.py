"""Realtime player contract: only complete PCM frames count as playback.

A WAV split in the middle of a sample must still reach the device as aligned
frames. Bytes that are not PCM WAV must not publish PLAYBACK_END.
"""
from __future__ import annotations

import struct
import sys
import types
from collections.abc import AsyncIterator

import pytest

from aituber.audio.player import RealtimeSoundDevicePlayer
from aituber.core.bus import EventBus
from aituber.core.events import EventType


class _FakeStream:
    instances: list["_FakeStream"] = []

    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.writes: list[bytes] = []
        self.started = False
        self.closed = False
        self.aborted = False
        _FakeStream.instances.append(self)

    def start(self) -> None:
        self.started = True

    def write(self, data: bytes) -> None:
        self.writes.append(bytes(data))

    def abort(self) -> None:
        self.aborted = True

    def stop(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_output(monkeypatch: pytest.MonkeyPatch):
    _FakeStream.instances = []
    module = types.ModuleType("sounddevice")
    module.RawOutputStream = _FakeStream  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sounddevice", module)
    return _FakeStream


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


async def _chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_split_pcm_frame_is_written_aligned(fake_output: type[_FakeStream]) -> None:
    """A 16-bit sample split across two chunks still plays as whole frames."""
    pcm = b"\x01\x00\x02\x00\x03\x00"
    wav = _wav(pcm)
    header_and_half = wav[: 44 + 1]
    rest = wav[44 + 1 :]
    player = RealtimeSoundDevicePlayer(stream_id="test")

    await player.play_stream(_chunks(header_and_half, rest), label="split")

    assert fake_output.instances, "expected an output stream"
    writes = fake_output.instances[-1].writes
    assert writes, "PCM never reached the device"
    assert all(len(chunk) % 2 == 0 for chunk in writes), writes
    assert b"".join(writes) == pcm


async def test_non_pcm_does_not_publish_playback_end(fake_output: type[_FakeStream]) -> None:
    bus = EventBus()
    sub = bus.subscribe()
    player = RealtimeSoundDevicePlayer(stream_id="test", bus=bus)

    with pytest.raises(Exception):
        await player.play_stream(_chunks(b"ID3" + b"\x00" * 32), label="mp3")

    types_seen = []
    while not sub.empty():
        types_seen.append(sub.get_nowait().type)
    assert EventType.PLAYBACK_END not in types_seen
    assert fake_output.instances == []


async def test_play_stream_does_not_resume_aborted_audio(fake_output: type[_FakeStream]) -> None:
    """stop_now sticks. A later play_stream must not clear it.

    Clearing inside play_stream would play the rest of the utterance that was
    just interrupted.
    """
    player = RealtimeSoundDevicePlayer(stream_id="test")
    await player.stop_now("vad")
    await player.play_stream(_chunks(_wav(b"\x01\x00\x02\x00")), label="aborted-chunk")

    assert player._stop_event.is_set()
    assert fake_output.instances == []
