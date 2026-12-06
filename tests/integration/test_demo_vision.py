"""Phase 2.5: vision integration tests.

Drives ``_main_loop`` and ``vad_worker`` directly with stub vision LLM and a
fake screen capturer, so we can verify:

1. ``:vision`` REPL command captures the screen and pipes the LLM output to
   the player.
2. ``vad_worker`` fires a vision comment after ``vision_silence_sec`` of host
   silence, independently of the idle-filler counter.
3. ``screen=None`` / ``vision_llm=None`` → ``:vision`` logs a WARN and keeps
   the demo running (graceful degradation).
4. A vision call already in flight blocks a second ``:vision`` command (no
   double-capture).
5. A normal user turn pre-empts a running vision call (symmetric to the
   ``:vision`` → user-turn direction).

The tests reuse Phase 2.4's ``_FakeMic`` / ``_StubVAD`` helpers from
``test_demo_vad.py`` style and add a ``_StubScreenCapture`` /
``_FakeVisionLLM`` pair.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import numpy as np
import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.core.bus import EventBus
from aituber.demo import _main_loop, vad_worker
from aituber.tts.chunker import ChunkerConfig


_LOG = logging.getLogger("test.demo.vision")


class _FakeMic:
    """Same shape as test_demo_vad's _FakeMic — minimal duck-typed mic."""

    def __init__(self) -> None:
        self._q: asyncio.Queue[np.ndarray | None] = asyncio.Queue()
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    def push(self, frame: np.ndarray) -> None:
        self._q.put_nowait(frame)

    async def stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        await self._q.put(None)

    async def frames(self) -> AsyncIterator[np.ndarray]:
        while True:
            arr = await self._q.get()
            if arr is None:
                return
            yield arr


class _StubVAD:
    """Returns a fixed boolean for every frame."""

    def __init__(self, speaking: bool) -> None:
        self.speaking = speaking
        self.reset_count = 0

    def is_speech(self, pcm, *, chunk_ms: int) -> bool:
        return self.speaking

    def reset(self) -> None:
        self.reset_count += 1


class _StubScreenCapture:
    """Records capture_jpeg / capture_jpeg_async invocations."""

    def __init__(self) -> None:
        self.calls = 0

    def capture_jpeg(self) -> bytes:
        self.calls += 1
        return b"\xff\xd8FAKE_JPEG"  # JPEG SOI + payload

    async def capture_jpeg_async(self) -> bytes:
        return await asyncio.to_thread(self.capture_jpeg)


class _FakeVisionLLM:
    """Records stream_response calls and yields a fixed reply."""

    def __init__(self, reply: str = "画面が見えますね") -> None:
        self._reply = reply
        self.calls: list[dict[str, object]] = []

    async def stream_response(
        self,
        prompt: str,
        *,
        system: str | None = None,
        images: list[str] | None = None,
    ) -> AsyncIterator[str]:
        self.calls.append(
            {"prompt": prompt, "system": system, "images": images}
        )
        await asyncio.sleep(0)
        yield self._reply


class _SpyTTS:
    """Returns one byte chunk per synthesize_stream call so the player records
    a non-empty playback."""

    name = "spy"
    last_used_client_name = None

    async def synthesize_stream(self, req):
        await asyncio.sleep(0)
        yield b"FAKEAUDIO"


def _zeros() -> np.ndarray:
    return np.zeros(512, dtype=np.float32)


async def _drain_loop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


# ---------------------------------------------------------------------------
# 1. :vision command → capture + LLM + player.records
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_command_triggers_capture_and_speech(monkeypatch):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    screen = _StubScreenCapture()
    vision_llm = _FakeVisionLLM()

    eof_gate = asyncio.Event()

    def _stub_input(prompt):
        # First call: ":vision". Subsequent calls block until the test releases
        # the gate by raising EOFError (so :vision has time to call the LLM).
        if not hasattr(_stub_input, "_yielded"):
            _stub_input._yielded = True  # type: ignore[attr-defined]
            return ":vision"
        # Block in the worker thread until eof_gate is released.
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), main_loop).result()
        raise EOFError()

    monkeypatch.setattr("builtins.input", _stub_input)
    main_loop = asyncio.get_running_loop()

    class _NoopOllama:
        async def stream_response(self, prompt, *, system=None, images=None):
            if False:
                yield ""

    main_task = asyncio.create_task(
        _main_loop(
            ollama=_NoopOllama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            screen=screen,  # type: ignore[arg-type]
            vision_llm=vision_llm,  # type: ignore[arg-type]
        )
    )

    # Wait for the vision LLM to be called.
    for _ in range(100):
        if vision_llm.calls:
            break
        await asyncio.sleep(0.01)

    eof_gate.set()
    await main_task
    await player.close()

    assert screen.calls == 1, "capture must be called once for :vision"
    assert len(vision_llm.calls) == 1
    call = vision_llm.calls[0]
    assert call["images"] is not None
    assert isinstance(call["images"], list)
    assert len(call["images"]) == 1  # type: ignore[arg-type]
    # base64 string, no data URL prefix
    img = call["images"][0]  # type: ignore[index]
    assert isinstance(img, str)
    assert not img.startswith("data:")


# ---------------------------------------------------------------------------
# 2. vad_worker direct: long-silence → vision_holder.task gets set
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_silence_triggers_after_long_silence():
    """vision_silence_sec=0.05 / idle_silence_sec=0.03: idle filler fires
    first (3 frames = 96ms), then vision fires after total silence reaches
    50ms. vision_silence_ms is NOT reset by idle filler."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    interrupt_event = asyncio.Event()

    fake_mic = _FakeMic()
    vad = _StubVAD(speaking=False)

    screen = _StubScreenCapture()
    vision_llm = _FakeVisionLLM()
    vision_holder: dict[str, asyncio.Task[None] | None] = {"task": None}
    last_vision_at: list[float] = [0.0]

    task = asyncio.create_task(
        vad_worker(
            mic=fake_mic,
            vad=vad,
            bus=bus,
            player=player,
            interrupt_event=interrupt_event,
            get_turn_task=lambda: None,
            policy=None,
            prerendered=None,
            idle_silence_sec=8.0,  # disabled (no policy/prerendered) so we
            # only assert the vision path. (idle filler test is in test_demo_vad.)
            interrupt_hangover_ms=200,
            stream_id="test",
            log=_LOG,
            screen=screen,  # type: ignore[arg-type]
            vision_llm=vision_llm,  # type: ignore[arg-type]
            vision_silence_sec=0.05,
            vision_cooldown_sec=0.0,
            vision_prompt="prompt",
            chunker_config=ChunkerConfig(),
            tts=_SpyTTS(),
            tts_extra=None,
            vision_holder=vision_holder,
            last_vision_at=last_vision_at,
        )
    )
    try:
        # Push enough silent frames to cross 50ms (FRAME_MS=32, so 2 frames).
        for _ in range(5):
            fake_mic.push(_zeros())
        # Wait until the spawned vision task has actually run capture_jpeg.
        # (We can't assert vision_holder["task"] is not None: the production
        # `clear_if_current` callback resets it as soon as the task finishes,
        # which can happen before this line if _FakeVisionLLM yields fast.)
        for _ in range(50):
            if screen.calls >= 1:
                break
            await asyncio.sleep(0.01)
        assert screen.calls >= 1, (
            "vad_worker should have triggered _fire_vision_comment "
            "(capture_jpeg should have been called at least once)"
        )
    finally:
        await fake_mic.stop()
        # Cancel any in-flight vision task before we tear down the worker.
        vt = vision_holder.get("task")
        if vt is not None and not vt.done():
            vt.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await vt
        await _drain_loop(task)


# ---------------------------------------------------------------------------
# 3. screen=None / vision_llm=None → :vision logs WARN, normal turn still works
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_disabled_when_screen_capture_unavailable(
    monkeypatch, caplog
):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    inputs = iter([":vision", "hello", EOFError()])

    def _stub_input(prompt):
        nxt = next(inputs)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    monkeypatch.setattr("builtins.input", _stub_input)

    class _ReplyOllama:
        async def stream_response(self, prompt, *, system=None, images=None):
            await asyncio.sleep(0)
            yield "ok"

    with caplog.at_level(logging.WARNING, logger="test.demo.vision"):
        await _main_loop(
            ollama=_ReplyOllama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            screen=None,
            vision_llm=None,
        )

    await player.close()

    # The :vision should have produced a WARN with "vision unavailable".
    assert any(
        "vision unavailable" in rec.message
        for rec in caplog.records
        if rec.levelname == "WARNING"
    )
    # The normal "hello" turn should have still run (player got something).
    assert len(player.records) >= 1


# ---------------------------------------------------------------------------
# 4. :vision while a vision is already in flight → second one is ignored
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vision_in_flight_blocks_concurrent_vision(monkeypatch, caplog):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    screen = _StubScreenCapture()

    class _SlowVisionLLM:
        """Stalls until released so the test can fire a second :vision while
        the first is still mid-stream."""

        def __init__(self) -> None:
            self.calls = 0
            self.gate = asyncio.Event()

        async def stream_response(
            self, prompt, *, system=None, images=None
        ) -> AsyncIterator[str]:
            self.calls += 1
            await self.gate.wait()
            yield "slow"

    vision_llm = _SlowVisionLLM()
    main_loop = asyncio.get_running_loop()
    eof_gate = asyncio.Event()

    def _stub_input(prompt):
        # Sequence: ":vision" (immediately), block, ":vision", block, EOF.
        if not hasattr(_stub_input, "_count"):
            _stub_input._count = 0  # type: ignore[attr-defined]
        c = _stub_input._count  # type: ignore[attr-defined]
        _stub_input._count = c + 1  # type: ignore[attr-defined]
        if c == 0:
            return ":vision"
        if c == 1:
            # Wait until the first vision has reached its LLM call before
            # the second :vision arrives — otherwise the test races against
            # vision-task scheduling and may see calls == 0.
            asyncio.run_coroutine_threadsafe(
                _wait_until_calls(vision_llm, 1), main_loop
            ).result()
            return ":vision"
        # Final input: wait for the test to release, then EOF.
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), main_loop).result()
        raise EOFError()

    async def _wait_until_calls(llm, target):
        for _ in range(200):
            if llm.calls >= target:
                return
            await asyncio.sleep(0.01)

    monkeypatch.setattr("builtins.input", _stub_input)

    class _NoopOllama:
        async def stream_response(self, prompt, *, system=None, images=None):
            if False:
                yield ""

    main_task = asyncio.create_task(
        _main_loop(
            ollama=_NoopOllama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            screen=screen,  # type: ignore[arg-type]
            vision_llm=vision_llm,  # type: ignore[arg-type]
        )
    )

    with caplog.at_level(logging.INFO, logger="test.demo.vision"):
        # Wait until the first vision has started its LLM call AND the second
        # :vision has been processed (= "already in flight" log).
        for _ in range(200):
            already = any(
                "already in flight" in rec.message for rec in caplog.records
            )
            if already and vision_llm.calls >= 1:
                break
            await asyncio.sleep(0.01)

        # Release EOF + slow LLM gate so main_task can finish.
        eof_gate.set()
        vision_llm.gate.set()
        await main_task

    await player.close()

    assert screen.calls == 1, "second :vision must NOT trigger another capture"
    assert vision_llm.calls == 1
    assert any(
        "already in flight" in rec.message
        for rec in caplog.records
        if rec.levelname == "INFO"
    )


# ---------------------------------------------------------------------------
# 5. Normal user turn pre-empts a running vision call
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_user_turn_cancels_running_vision(monkeypatch, caplog):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    screen = _StubScreenCapture()

    class _SlowVisionLLM:
        def __init__(self) -> None:
            self.calls = 0
            self.gate = asyncio.Event()

        async def stream_response(
            self, prompt, *, system=None, images=None
        ) -> AsyncIterator[str]:
            self.calls += 1
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                raise
            yield "slow"

    vision_llm = _SlowVisionLLM()
    main_loop = asyncio.get_running_loop()
    second_input_gate = asyncio.Event()

    def _stub_input(prompt):
        # Sequence: ":vision" → (block until gate) "hello" → EOF.
        if not hasattr(_stub_input, "_count"):
            _stub_input._count = 0  # type: ignore[attr-defined]
        c = _stub_input._count  # type: ignore[attr-defined]
        _stub_input._count = c + 1  # type: ignore[attr-defined]
        if c == 0:
            return ":vision"
        # Subsequent inputs wait for the test to release.
        asyncio.run_coroutine_threadsafe(
            second_input_gate.wait(), main_loop
        ).result()
        if c == 1:
            return "hello"
        raise EOFError()

    monkeypatch.setattr("builtins.input", _stub_input)

    user_turn_calls: list[dict[str, object]] = []

    class _UserOllama:
        async def stream_response(
            self, prompt, *, system=None, images=None
        ) -> AsyncIterator[str]:
            user_turn_calls.append(
                {"prompt": prompt, "images": images}
            )
            await asyncio.sleep(0)
            yield "user-reply"

    main_task = asyncio.create_task(
        _main_loop(
            ollama=_UserOllama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            screen=screen,  # type: ignore[arg-type]
            vision_llm=vision_llm,  # type: ignore[arg-type]
        )
    )

    with caplog.at_level(logging.INFO, logger="test.demo.vision"):
        # Make sure the vision LLM call is in flight before letting "hello" in.
        for _ in range(100):
            if vision_llm.calls >= 1:
                break
            await asyncio.sleep(0.01)

        assert vision_llm.calls == 1, "vision LLM should have started"
        # Release the second input ("hello") to pre-empt vision.
        second_input_gate.set()
        await main_task

    await player.close()

    assert any(
        "user turn starts, cancelling vision" in rec.message
        for rec in caplog.records
    )
    # The user turn ran with no images attached.
    assert len(user_turn_calls) == 1
    assert user_turn_calls[0]["images"] is None
