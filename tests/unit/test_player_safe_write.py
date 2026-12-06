"""Regression tests for RealtimeSoundDevicePlayer's _safe_write helper.

The Phase 2.4 VAD interrupt path exposed a race where ``stop_now`` tears down
the underlying ``sd.RawOutputStream`` mid-write, causing PortAudio to raise
``-9986`` and crash the demo. ``_safe_write`` swallows the race when
``_stop_event`` is set; this file pins that contract.
"""
from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

from aituber.audio.player import RealtimeSoundDevicePlayer


@pytest.mark.asyncio
async def test_safe_write_swallows_error_when_stop_event_set():
    """A write that fails after ``stop_now`` was issued returns False instead
    of letting the PortAudio exception bubble up."""
    player = RealtimeSoundDevicePlayer(stream_id="test")
    fake_stream = MagicMock()
    fake_stream.write.side_effect = RuntimeError("PortAudio teardown")
    player._current_stream = fake_stream
    player._stop_event.set()

    result = await player._safe_write(b"\x00" * 16)

    assert result is False, "should return False without re-raising"


@pytest.mark.asyncio
async def test_safe_write_succeeds_normally():
    """Without an interrupt, _safe_write writes through to the stream."""
    player = RealtimeSoundDevicePlayer(stream_id="test")
    fake_stream = MagicMock()
    player._current_stream = fake_stream

    result = await player._safe_write(b"\x00" * 16)

    assert result is True
    fake_stream.write.assert_called_once()


@pytest.mark.asyncio
async def test_safe_write_reraises_when_no_stop_in_flight():
    """If the stream errors and stop_now hasn't been called, the exception
    must propagate so legitimate device problems aren't hidden."""
    player = RealtimeSoundDevicePlayer(stream_id="test")
    fake_stream = MagicMock()
    fake_stream.write.side_effect = RuntimeError("device gone")
    player._current_stream = fake_stream
    # _stop_event NOT set

    with pytest.raises(RuntimeError, match="device gone"):
        await player._safe_write(b"\x00" * 16)


@pytest.mark.asyncio
async def test_safe_write_returns_false_when_stream_already_torn_down():
    """If the stream got nulled out (teardown completed) before we entered
    the helper, return False rather than blowing up on attribute access."""
    player = RealtimeSoundDevicePlayer(stream_id="test")
    player._current_stream = None

    result = await player._safe_write(b"\x00" * 16)

    assert result is False


@pytest.mark.asyncio
async def test_play_stream_aborts_when_stop_flag_sticky():
    """After ``stop_now`` runs, subsequent ``play_stream`` calls must NOT open
    a new PortAudio stream (which would race the teardown thread on macOS and
    SIGTRAP). They drain the producer and publish PLAYBACK_STOP/aborted."""
    from aituber.core.bus import EventBus
    from aituber.core.events import EventType

    bus = EventBus()
    player = RealtimeSoundDevicePlayer(stream_id="test", bus=bus)
    sub = bus.subscribe()

    # Simulate that stop_now ran and tore down the stream.
    player._stop_event.set()

    async def gen():
        yield b"\x00" * 32
        yield b"\x00" * 32

    await player.play_stream(gen(), label="chunk-after-stop")

    # No record should have been added because the playback was aborted.
    assert not player.records, "no PlaybackRecord should be added when sticky-stopped"

    # PLAYBACK_STOP/aborted event should have been published.
    seen_aborted = False
    while not sub.empty():
        ev = sub.get_nowait()
        if ev.type == EventType.PLAYBACK_STOP and ev.payload.get("reason") == "aborted":
            seen_aborted = True
    assert seen_aborted


@pytest.mark.asyncio
async def test_reset_clears_sticky_stop():
    """``reset()`` clears the sticky stop flag so the next play_stream can
    actually play."""
    player = RealtimeSoundDevicePlayer(stream_id="test")
    player._stop_event.set()

    player.reset()

    assert not player._stop_event.is_set()
