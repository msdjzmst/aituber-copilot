"""Host microphone capture for VAD.

Yields fixed 512-sample float32 frames at 16 kHz so ``SileroVADAdapter`` /
``EnergyVAD`` can consume them directly without intermediate resampling. Audio
bytes do NOT leave this module — purely a VAD input path, never an LLM/Gemini
input.

PortAudio callbacks run on a realtime thread, so the queue handoff uses
``loop.call_soon_threadsafe`` to schedule the enqueue back on the asyncio event
loop. Backpressure is intentional: if the consumer falls behind we drop frames
rather than block the audio device.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import numpy as np

_log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_SIZE = 512  # silero v5 hard-requires 512 samples at 16 kHz
FRAME_MS = int(1000 * FRAME_SIZE / SAMPLE_RATE)  # 32


class MicCapture:
    """Wraps ``sd.InputStream`` and exposes float32 frames via ``asyncio.Queue``.

    Queue size (default 8 frames ≈ 256 ms) is intentional backpressure: if the
    consumer can't keep up, frames are dropped at the audio thread boundary
    rather than blocking PortAudio's realtime thread.
    """

    def __init__(
        self,
        *,
        device: int | str | None = None,
        log: logging.Logger = _log,
        queue_size: int = 8,
    ) -> None:
        self.device = device
        self.log = log
        self._stream = None  # type: ignore[var-annotated]
        self._q: asyncio.Queue[np.ndarray | None] = asyncio.Queue(maxsize=queue_size)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._dropped = 0
        self._stopped = False

    async def start(self) -> None:
        # Guard against accidental double-start: a stale stream handle would
        # leak a PortAudio device and silently keep delivering callbacks into
        # the prior loop reference.
        if self._stream is not None:
            raise RuntimeError("MicCapture already started")
        import sounddevice as sd  # lazy so unit tests can patch without import error

        self._loop = asyncio.get_running_loop()
        self._stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="float32",
            blocksize=FRAME_SIZE,
            device=self.device,
            callback=self._on_audio,
        )
        self._stream.start()
        try:
            info = sd.query_devices(self._stream.device, kind="input")
            name = info["name"] if isinstance(info, dict) else str(info)
        except Exception:  # noqa: BLE001 — device introspection is best-effort
            name = "<unknown>"
        self.log.info("[INFO] mic: %s (%dHz, mono)", name, SAMPLE_RATE)

    def _on_audio(self, indata, frames, time_info, status) -> None:
        # Realtime PortAudio callback. Keep fast: copy then thread-safe schedule.
        if status:
            self.log.debug("[MIC] portaudio status=%s", status)
        arr = np.asarray(indata[:, 0], dtype=np.float32).copy()
        loop = self._loop
        if loop is not None and not self._stopped:
            loop.call_soon_threadsafe(self._enqueue, arr)

    def _enqueue(self, arr: np.ndarray) -> None:
        try:
            self._q.put_nowait(arr)
        except asyncio.QueueFull:
            self._dropped += 1
            if self._dropped == 1 or self._dropped % 50 == 0:
                self.log.warning(
                    "[WARN] mic queue full, dropped %d frames", self._dropped
                )

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception as exc:  # noqa: BLE001 — shutdown best-effort
                self.log.warning(
                    "[WARN] mic stop failed: %s: %s",
                    type(exc).__name__,
                    str(exc) or "(no message)",
                )
            self._stream = None
        # Sentinel ends frames() iterator cleanly. The non-await path matters:
        # if the consumer was cancelled while the queue was full, ``await put``
        # would block forever waiting for a getter that never returns. Drop one
        # buffered frame to make room and use put_nowait so shutdown is
        # guaranteed to complete.
        try:
            self._q.put_nowait(None)
        except asyncio.QueueFull:
            with contextlib.suppress(asyncio.QueueEmpty):
                self._q.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                self._q.put_nowait(None)

    async def frames(self) -> AsyncIterator[np.ndarray]:
        while True:
            arr = await self._q.get()
            if arr is None:
                return
            yield arr
