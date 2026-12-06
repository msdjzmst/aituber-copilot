"""Unit tests for MicCapture (sounddevice InputStream wrapper).

The tests stub out ``sounddevice.InputStream`` and ``sounddevice.query_devices``
so they can run on machines without an actual mic. The PortAudio realtime
callback is invoked synchronously from the test, then ``asyncio.sleep(0)``
drains the ``call_soon_threadsafe`` schedule onto the event loop.
"""
from __future__ import annotations

import asyncio
import sys
import types
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

# .[dev] does not install sounddevice. Put a stub in sys.modules before
# unittest.mock imports the real package. If the audio extra is installed,
# leave the real module in place and patch that.
if "sounddevice" not in sys.modules:
    try:
        import sounddevice as _sd  # noqa: F401
    except ImportError:
        _stub = types.ModuleType("sounddevice")
        _stub.InputStream = MagicMock  # type: ignore[attr-defined]
        _stub.query_devices = MagicMock  # type: ignore[attr-defined]
        sys.modules["sounddevice"] = _stub

from aituber.audio.mic import FRAME_SIZE, MicCapture


def _make_indata(value: float = 0.5) -> np.ndarray:
    arr = np.zeros((FRAME_SIZE, 1), dtype=np.float32)
    arr[:, 0] = value
    return arr


@pytest.mark.asyncio
async def test_mic_yields_frames():
    """callback で 512 sample push → frames() から取得できる."""
    with patch("sounddevice.InputStream") as mock_input_stream_cls, patch(
        "sounddevice.query_devices"
    ) as mock_query:
        mock_query.return_value = {"name": "Test Mic"}
        mock_stream = MagicMock()
        mock_stream.device = None
        mock_input_stream_cls.return_value = mock_stream

        mic = MicCapture()
        await mic.start()

        cb = mock_input_stream_cls.call_args.kwargs["callback"]
        cb(_make_indata(0.5), FRAME_SIZE, None, None)
        await asyncio.sleep(0)

        it = mic.frames().__aiter__()
        frame = await asyncio.wait_for(it.__anext__(), timeout=0.5)
        assert frame.shape == (FRAME_SIZE,)
        assert frame.dtype == np.float32
        assert np.allclose(frame, 0.5)

        await mic.stop()


@pytest.mark.asyncio
async def test_mic_open_failure_raises():
    """sd.InputStream(...) が例外を上げたら start() で raise."""
    with patch("sounddevice.InputStream") as mock_input_stream_cls:
        mock_input_stream_cls.side_effect = RuntimeError("device unavailable")

        mic = MicCapture(device=99999)
        with pytest.raises(RuntimeError, match="device unavailable"):
            await mic.start()


@pytest.mark.asyncio
async def test_mic_stop_terminates_iterator():
    """stop() 後 frames() は最後のフレーム後 StopAsyncIteration."""
    with patch("sounddevice.InputStream") as mock_input_stream_cls, patch(
        "sounddevice.query_devices"
    ) as mock_query:
        mock_query.return_value = {"name": "Test Mic"}
        mock_stream = MagicMock()
        mock_stream.device = None
        mock_input_stream_cls.return_value = mock_stream

        mic = MicCapture()
        await mic.start()

        cb = mock_input_stream_cls.call_args.kwargs["callback"]
        cb(_make_indata(0.1), FRAME_SIZE, None, None)
        await asyncio.sleep(0)

        await mic.stop()

        frames: list[np.ndarray] = []
        async for f in mic.frames():
            frames.append(f)
        assert len(frames) == 1
        assert np.allclose(frames[0], 0.1)
        # stop() should have closed the underlying stream
        mock_stream.stop.assert_called_once()
        mock_stream.close.assert_called_once()
