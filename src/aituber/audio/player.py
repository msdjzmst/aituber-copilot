from __future__ import annotations

import asyncio
import contextlib
import logging
import struct
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from aituber.core.bus import EventBus
from aituber.core.events import AppEvent, EventType


log = logging.getLogger(__name__)


class AudioPlayer(Protocol):
    async def start(self) -> None: ...
    async def play_stream(self, chunks: AsyncIterator[bytes], *, label: str) -> None: ...
    async def play_file(self, path: str, *, label: str) -> None: ...
    async def stop_now(self, reason: str) -> None: ...
    def reset(self) -> None: ...
    async def close(self) -> None: ...


@dataclass(slots=True)
class PlaybackRecord:
    label: str
    chunks: int = 0
    bytes_count: int = 0
    stopped: bool = False


class InterruptibleMemoryAudioPlayer:
    """Test-friendly interruptible player.

    It consumes async byte chunks and simulates tiny playback intervals. The
    class has the same cancellation semantics expected from a real player:
    stop_now() sets an interrupt flag and cancels the current playback task.
    """

    def __init__(self, *, stream_id: str = "local-test", bus: EventBus | None = None) -> None:
        self.stream_id = stream_id
        self.bus = bus or EventBus()
        self.records: list[PlaybackRecord] = []
        self._current_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._closed = False

    async def start(self) -> None:
        self._closed = False

    async def play_file(self, path: str, *, label: str) -> None:
        async def gen() -> AsyncIterator[bytes]:
            with open(path, "rb") as f:
                while True:
                    data = f.read(4096)
                    if not data:
                        break
                    yield data
        await self.play_stream(gen(), label=label)

    async def play_stream(self, chunks: AsyncIterator[bytes], *, label: str) -> None:
        if self._closed:
            raise RuntimeError("player is closed")
        await self.stop_now("new_playback")
        self._stop_event.clear()
        record = PlaybackRecord(label=label)
        self.records.append(record)

        async def runner() -> None:
            await self.bus.publish(AppEvent.make(EventType.PLAYBACK_START, self.stream_id, label=label))
            try:
                async for chunk in chunks:
                    if self._stop_event.is_set():
                        record.stopped = True
                        break
                    record.chunks += 1
                    record.bytes_count += len(chunk)
                    # Simulate output device buffering. Real player should write
                    # chunk into a ring buffer instead.
                    await asyncio.sleep(0.002)
                if record.stopped or self._stop_event.is_set():
                    record.stopped = True
                    await self.bus.publish(AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, label=label, reason="interrupted"))
                else:
                    await self.bus.publish(AppEvent.make(EventType.PLAYBACK_END, self.stream_id, label=label))
            except asyncio.CancelledError:
                record.stopped = True
                await self.bus.publish(AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, label=label, reason="cancelled"))
                raise

        self._current_task = asyncio.create_task(runner())
        try:
            await self._current_task
        finally:
            self._current_task = None

    async def stop_now(self, reason: str) -> None:
        self._stop_event.set()
        task = self._current_task
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await self.bus.publish(AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, reason=reason))

    def reset(self) -> None:
        """API-compatible no-op clear so the demo can treat both players
        uniformly. The in-memory player uses 'last wins' semantics inside
        ``play_stream`` already, so a sticky stop flag is not needed; this
        method exists to keep the protocol symmetric."""
        self._stop_event.clear()

    async def close(self) -> None:
        await self.stop_now("close")
        self._closed = True


def _parse_wav_header(buf: bytes) -> tuple[int, int, int, int] | None:
    """Parse a WAV (RIFF/WAVE) header from the leading bytes of *buf*.

    Returns ``(sample_rate, num_channels, bits_per_sample, data_start_offset)``
    once both the ``fmt`` and ``data`` chunks have been seen, otherwise ``None``
    so the caller can wait for more bytes. The data offset points at the start
    of the PCM payload (i.e. just past ``data`` chunk header).
    """

    if len(buf) < 12 or buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
        return None
    pos = 12
    sr: int | None = None
    ch: int | None = None
    bits: int | None = None
    while pos + 8 <= len(buf):
        chunk_id = buf[pos:pos + 4]
        chunk_size = struct.unpack("<I", buf[pos + 4:pos + 8])[0]
        body_start = pos + 8
        body_end = body_start + chunk_size
        if chunk_id == b"fmt ":
            if body_end > len(buf) or chunk_size < 16:
                return None
            (audio_format, ch, sr, _byte_rate, _block_align, bits) = struct.unpack(
                "<HHIIHH", buf[body_start:body_start + 16]
            )
            if audio_format != 1:
                # 1 = PCM. AivisSpeech / VOICEVOX always emit PCM, but malformed
                # or differently-encoded WAV (IEEE float, A-law, etc.) would
                # silently decode as garbage on RawOutputStream. Fail fast.
                raise ValueError(
                    f"Unsupported WAV audio format {audio_format} (only PCM=1 is supported)"
                )
        elif chunk_id == b"data":
            if sr is None or ch is None or bits is None:
                return None
            return sr, ch, bits, body_start
        pos = body_end + (chunk_size & 1)  # WAV chunks are word-aligned
    return None


class RealtimeSoundDevicePlayer:
    """Realtime audio player backed by ``sounddevice.RawOutputStream``.

    The player accepts an ``AsyncIterator[bytes]`` of WAV chunks (header in the
    first chunk, raw PCM thereafter — the layout AivisSpeech / VOICEVOX return)
    and starts pushing samples to the OS audio device as soon as the WAV header
    is parsed.

    Concurrency model:
    - ``play_stream`` calls are serialized with an internal ``asyncio.Lock`` so
      consecutive utterances are queued (the second call waits until the first
      one finishes naturally). To pre-empt the current playback, callers must
      explicitly invoke ``stop_now()``; that flips an event and aborts the
      underlying ``OutputStream`` so audio dies within ~tens of milliseconds.
    - The ``RawOutputStream`` is **persisted** across consecutive
      ``play_stream`` calls when the WAV format matches. This lets sentence-
      boundary chunks flow into the same OS audio buffer with no open/close
      gap, which removes the ~50–200ms hiccup that was audible between
      sentence chunks. The stream is torn down on ``stop_now`` / ``close`` /
      format-change only.
    """

    def __init__(self, *, stream_id: str = "local", bus: EventBus | None = None) -> None:
        self.stream_id = stream_id
        self.bus = bus or EventBus()
        self.records: list[PlaybackRecord] = []
        self._play_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._current_stream = None  # type: ignore[var-annotated]
        self._stream_format: tuple[int, int, str] | None = None
        self._pcm_pending = b""
        self._frame_bytes = 2
        self._closed = False

    async def start(self) -> None:
        self._closed = False

    async def play_file(self, path: str, *, label: str) -> None:
        async def gen() -> AsyncIterator[bytes]:
            with open(path, "rb") as f:
                while True:
                    data = f.read(4096)
                    if not data:
                        break
                    yield data
        await self.play_stream(gen(), label=label)

    async def play_stream(self, chunks: AsyncIterator[bytes], *, label: str) -> None:
        if self._closed:
            raise RuntimeError("player is closed")

        # Serialize playbacks. stop_now() does not take this lock so it can
        # interrupt the in-flight playback and the awaiter unwinds normally.
        async with self._play_lock:
            # Sticky-stop semantics: once stop_now() runs, every subsequent
            # play_stream returns early until reset() is called explicitly.
            # Without this, a queued chunk would race stop_now's teardown
            # thread over PortAudio's device handle and SIGTRAP the process
            # (Phase 2.4 VAD interrupt path).
            if self._stop_event.is_set():
                async for _ in chunks:  # drain producer so it doesn't hang
                    pass
                await self.bus.publish(
                    AppEvent.make(
                        EventType.PLAYBACK_STOP,
                        self.stream_id,
                        label=label,
                        reason="aborted",
                    )
                )
                return

            import sounddevice as sd  # imported lazily so unit tests don't need the lib

            record = PlaybackRecord(label=label)
            self.records.append(record)

            buffer = b""
            header_parsed = False
            try:
                async for chunk in chunks:
                    if self._stop_event.is_set():
                        record.stopped = True
                        break
                    if not chunk:
                        continue

                    if not header_parsed:
                        buffer += chunk
                        parsed = _parse_wav_header(buffer)
                        if parsed is None:
                            continue
                        sr, ch, bits, data_start = parsed
                        dtype = _dtype_for_bits(bits)
                        new_format = (sr, ch, dtype)

                        # Reuse the persistent stream if the WAV format hasn't
                        # changed; otherwise re-open. AivisSpeech is fixed at
                        # 24000Hz/mono/16bit so reuse is the common path.
                        if (
                            self._current_stream is None
                            or self._stream_format != new_format
                        ):
                            if self._current_stream is not None:
                                with contextlib.suppress(Exception):
                                    await asyncio.to_thread(self._current_stream.close)
                            self._current_stream = sd.RawOutputStream(
                                samplerate=sr, channels=ch, dtype=dtype
                            )
                            self._current_stream.start()
                            self._stream_format = new_format

                        await self.bus.publish(
                            AppEvent.make(
                                EventType.PLAYBACK_START,
                                self.stream_id,
                                label=label,
                                samplerate=sr,
                                channels=ch,
                                bits=bits,
                            )
                        )
                        header_parsed = True
                        self._frame_bytes = max(1, (bits // 8) * ch)
                        self._pcm_pending = b""
                        if not await self._write_pcm(buffer[data_start:], record):
                            record.stopped = True
                            break
                    else:
                        if not await self._write_pcm(chunk, record):
                            record.stopped = True
                            break

                # End of input. Keep the stream open so the next utterance
                # can flow in seamlessly. Only tear down on interrupt.
                # Drop a trailing partial sample. It is not a whole frame.
                self._pcm_pending = b""
                if not header_parsed and not (record.stopped or self._stop_event.is_set()):
                    raise RuntimeError("unplayable audio: expected PCM WAV")
                if record.stopped or self._stop_event.is_set():
                    self._teardown_stream(abort=True)
                    await self.bus.publish(
                        AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, label=label, reason="interrupted")
                    )
                else:
                    await self.bus.publish(
                        AppEvent.make(EventType.PLAYBACK_END, self.stream_id, label=label)
                    )
            except asyncio.CancelledError:
                record.stopped = True
                self._teardown_stream(abort=True)
                await self.bus.publish(
                    AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, label=label, reason="cancelled")
                )
                raise

    async def _write_pcm(self, chunk: bytes, record: PlaybackRecord) -> bool:
        """Write only whole PCM frames. Keep a short tail for the next chunk."""
        if not chunk and not self._pcm_pending:
            return True
        pending = self._pcm_pending + chunk
        frame = self._frame_bytes
        whole = len(pending) - (len(pending) % frame)
        self._pcm_pending = pending[whole:]
        if whole == 0:
            return True
        block = pending[:whole]
        record.chunks += 1
        record.bytes_count += len(block)
        return await self._safe_write(block)

    async def _safe_write(self, chunk: bytes) -> bool:
        """Write a chunk, swallowing the race where ``stop_now`` tore the
        stream down mid-write.

        ``stop_now`` runs ``stream.abort() + stream.close()`` from one thread
        while the audio loop's ``to_thread(stream.write)`` may already be in
        flight on another. PortAudio raises in that case (most commonly
        ``-9986`` Internal PortAudio error). When ``_stop_event`` is set or
        the stream has already been torn down, treat the failure as a normal
        early stop and return False; otherwise re-raise so a real device
        error still surfaces.
        """
        stream = self._current_stream
        if stream is None or self._stop_event.is_set():
            return False
        try:
            await asyncio.to_thread(stream.write, chunk)
            return True
        except Exception:
            if self._stop_event.is_set() or self._current_stream is None:
                return False
            raise

    def _teardown_stream(self, *, abort: bool) -> None:
        """Synchronously dispose the persistent OutputStream. ``abort=True``
        kills any audio still in the OS buffer; ``abort=False`` lets it drain.
        """

        stream = self._current_stream
        if stream is not None:
            try:
                if abort:
                    stream.abort()
                else:
                    stream.stop()
            except Exception:  # noqa: BLE001
                pass
            with contextlib.suppress(Exception):
                stream.close()
        self._current_stream = None
        self._stream_format = None
        self._pcm_pending = b""

    async def stop_now(self, reason: str) -> None:
        self._stop_event.set()
        await asyncio.to_thread(self._teardown_stream, abort=True)
        await self.bus.publish(AppEvent.make(EventType.PLAYBACK_STOP, self.stream_id, reason=reason))

    def reset(self) -> None:
        """Clear the sticky stop flag so subsequent ``play_stream`` calls can
        start fresh playbacks. Call this from the turn loop **before** queuing
        the next turn's audio — otherwise the VAD interrupt that just ended
        will keep aborting subsequent chunks. No-op if the flag is already
        cleared."""
        self._stop_event.clear()

    async def close(self) -> None:
        # Drain on graceful close so trailing audio finishes playing.
        await asyncio.to_thread(self._teardown_stream, abort=False)
        self._closed = True


def is_playable_pcm_wav(buf: bytes) -> bool:
    """True when *buf* is a PCM WAV the realtime player can open."""
    try:
        return _parse_wav_header(buf) is not None
    except ValueError:
        return False


def _dtype_for_bits(bits: int) -> str:
    if bits == 16:
        return "int16"
    if bits == 32:
        return "int32"
    if bits == 8:
        return "int8"
    raise ValueError(f"Unsupported PCM bit depth from WAV header: {bits}")


class SoundDeviceAudioPlayer:
    """Public name kept stable; delegates to RealtimeSoundDevicePlayer.

    Older code paths and tests import ``SoundDeviceAudioPlayer``; we route
    those through the realtime implementation so production callers get real
    audio without touching imports.
    """

    def __init__(self, *, stream_id: str = "local", bus: EventBus | None = None) -> None:
        self._impl = RealtimeSoundDevicePlayer(stream_id=stream_id, bus=bus)

    @property
    def records(self) -> list[PlaybackRecord]:
        return self._impl.records

    async def start(self) -> None:
        await self._impl.start()

    async def play_stream(self, chunks: AsyncIterator[bytes], *, label: str) -> None:
        await self._impl.play_stream(chunks, label=label)

    async def play_file(self, path: str, *, label: str) -> None:
        await self._impl.play_file(path, label=label)

    async def stop_now(self, reason: str) -> None:
        await self._impl.stop_now(reason)

    def reset(self) -> None:
        self._impl.reset()

    async def close(self) -> None:
        await self._impl.close()
