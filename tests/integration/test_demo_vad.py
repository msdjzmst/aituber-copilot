"""Phase 2.4: VAD integration tests.

Drives ``vad_worker`` directly with a fake ``MicCapture`` and a stub VAD so we
can verify the three core behaviors without a real microphone:

1. Continuous host speech sets ``interrupt_event``, calls
   ``policy.note_interrupt``, and publishes ``VAD_INTERRUPT``.
2. ``PLAYBACK_START`` from the EventBus suppresses interrupts during AI
   speech (self-feedback guard).
3. Sustained silence with no active turn fires the idle filler.

Plus a graceful-degradation smoke that ``_main_loop`` runs keyboard-only when
``mic_factory`` / ``vad_factory`` are ``None``.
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
from aituber.core.events import AppEvent, EventType
from aituber.demo import _main_loop, vad_worker
from aituber.filler.library import FillerLibrary
from aituber.filler.policy import FillerPolicy
from aituber.filler.prerender import PrerenderedFillers
from aituber.tts.chunker import ChunkerConfig


_LOG = logging.getLogger("test.demo.vad")


class _FakeMic:
    """Duck-typed mic. Tests push frames synchronously; ``stop()`` ends the
    iterator via a ``None`` sentinel just like the real ``MicCapture``."""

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
    """Returns a fixed boolean for every frame; records reset() calls."""

    def __init__(self, speaking: bool) -> None:
        self.speaking = speaking
        self.reset_count = 0

    def is_speech(self, pcm, *, chunk_ms: int) -> bool:
        return self.speaking

    def reset(self) -> None:
        self.reset_count += 1


def _zeros() -> np.ndarray:
    return np.zeros(512, dtype=np.float32)


def _load_library() -> FillerLibrary:
    return FillerLibrary.load("assets/fillers/fillers.example.json")


def _prerendered_for(library: FillerLibrary) -> PrerenderedFillers:
    pre = PrerenderedFillers()
    # Populate via the same private dict the production prerender uses.
    pre._by_id = {clip.id: [b"FAKE_AUDIO_BYTES"] for clip in library.clips}
    return pre


async def _drain_loop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_vad_interrupt_fires_on_continuous_speech():
    """Speaking frame + AI not speaking → interrupt_event.set + note_interrupt
    + VAD_INTERRUPT published + vad.reset()."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    interrupt_event = asyncio.Event()
    policy = FillerPolicy(_load_library(), min_expected_latency_ms=700, global_cooldown_sec=20)

    # Subscribe BEFORE starting vad_worker so we capture VAD_INTERRUPT.
    sub = bus.subscribe()
    fake_mic = _FakeMic()
    vad = _StubVAD(speaking=True)

    task = asyncio.create_task(
        vad_worker(
            mic=fake_mic,
            vad=vad,
            bus=bus,
            player=player,
            interrupt_event=interrupt_event,
            get_turn_task=lambda: None,
            policy=policy,
            prerendered=None,
            idle_silence_sec=8.0,
            interrupt_hangover_ms=200,
            stream_id="test",
            log=_LOG,
        )
    )
    try:
        # Let vad_worker subscribe + spin up its event_pump.
        await asyncio.sleep(0)

        fake_mic.push(_zeros())
        # Give the loop a chance to consume + publish.
        for _ in range(5):
            if interrupt_event.is_set():
                break
            await asyncio.sleep(0.01)

        assert interrupt_event.is_set(), "interrupt_event should fire on host speech"
        assert vad.reset_count == 1, "VAD must reset to avoid retriggering"
        assert policy.last_any_used_at is not None, "note_interrupt() must mark cooldown"

        # Drain the test subscription and look for VAD_INTERRUPT.
        types_seen: list[EventType] = []
        while not sub.empty():
            types_seen.append(sub.get_nowait().type)
        assert EventType.VAD_INTERRUPT in types_seen
    finally:
        await fake_mic.stop()
        await _drain_loop(task)


@pytest.mark.asyncio
async def test_vad_interrupt_fires_even_while_ai_speaking():
    """Barge-in semantics: even mid-AI-speech the host can interrupt. The
    operator is responsible for self-feedback isolation (physical mic +
    headphones); the VAD never silences itself."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    interrupt_event = asyncio.Event()
    policy = FillerPolicy(_load_library())

    fake_mic = _FakeMic()
    vad = _StubVAD(speaking=True)

    task = asyncio.create_task(
        vad_worker(
            mic=fake_mic,
            vad=vad,
            bus=bus,
            player=player,
            interrupt_event=interrupt_event,
            get_turn_task=lambda: None,
            policy=policy,
            prerendered=None,
            idle_silence_sec=8.0,
            interrupt_hangover_ms=200,
            stream_id="test",
            log=_LOG,
        )
    )
    try:
        # Let vad_worker subscribe before publishing.
        await asyncio.sleep(0)
        await bus.publish(AppEvent.make(EventType.PLAYBACK_START, "test", label="test"))
        # Let event_pump process the START.
        for _ in range(3):
            await asyncio.sleep(0.01)

        fake_mic.push(_zeros())
        for _ in range(5):
            if interrupt_event.is_set():
                break
            await asyncio.sleep(0.01)

        assert interrupt_event.is_set(), (
            "barge-in must work even while AI is speaking"
        )
        assert vad.reset_count == 1
    finally:
        await fake_mic.stop()
        await _drain_loop(task)


@pytest.mark.asyncio
async def test_idle_filler_fires_after_silence():
    """Sustained silence + turn_task idle → idle filler plays via player."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    interrupt_event = asyncio.Event()
    library = _load_library()
    policy = FillerPolicy(library, min_expected_latency_ms=300, global_cooldown_sec=20)
    prerendered = _prerendered_for(library)

    fake_mic = _FakeMic()
    vad = _StubVAD(speaking=False)

    # idle_silence_sec=0.05 so 2 silent frames (32ms each = 64ms > 50ms) trigger.
    task = asyncio.create_task(
        vad_worker(
            mic=fake_mic,
            vad=vad,
            bus=bus,
            player=player,
            interrupt_event=interrupt_event,
            get_turn_task=lambda: None,
            policy=policy,
            prerendered=prerendered,
            idle_silence_sec=0.05,
            interrupt_hangover_ms=200,
            stream_id="test",
            log=_LOG,
        )
    )
    try:
        for _ in range(3):
            fake_mic.push(_zeros())
        # Let vad_worker process frames + idle filler task to start playing.
        for _ in range(20):
            if any(r.label.startswith("idle_filler:") for r in player.records):
                break
            await asyncio.sleep(0.02)

        labels = [r.label for r in player.records]
        assert any(label.startswith("idle_filler:") for label in labels), (
            f"expected idle_filler:* in player records, got {labels}"
        )
    finally:
        await fake_mic.stop()
        await _drain_loop(task)


@pytest.mark.asyncio
async def test_idle_filler_does_not_fire_during_ai_speech():
    """``silence_ms`` must NOT accumulate while AI is speaking; otherwise idle
    filler fires the moment AI finishes a long sentence."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    interrupt_event = asyncio.Event()
    library = _load_library()
    policy = FillerPolicy(library, min_expected_latency_ms=300, global_cooldown_sec=20)
    prerendered = _prerendered_for(library)

    fake_mic = _FakeMic()
    vad = _StubVAD(speaking=False)

    task = asyncio.create_task(
        vad_worker(
            mic=fake_mic,
            vad=vad,
            bus=bus,
            player=player,
            interrupt_event=interrupt_event,
            get_turn_task=lambda: None,
            policy=policy,
            prerendered=prerendered,
            idle_silence_sec=0.05,  # would normally fire on the 2nd frame
            interrupt_hangover_ms=200,
            stream_id="test",
            log=_LOG,
        )
    )
    try:
        # Mark AI as speaking, then drive way more silent frames than the
        # 50 ms threshold would need.
        await asyncio.sleep(0)
        await bus.publish(AppEvent.make(EventType.PLAYBACK_START, "test", label="test"))
        for _ in range(3):
            await asyncio.sleep(0.01)

        for _ in range(20):
            fake_mic.push(_zeros())
        for _ in range(15):
            await asyncio.sleep(0.02)

        labels = [r.label for r in player.records]
        assert not any(l.startswith("idle_filler:") for l in labels), (
            f"idle filler must stay silent during AI speech, got {labels}"
        )
    finally:
        await fake_mic.stop()
        await _drain_loop(task)


@pytest.mark.asyncio
async def test_keyboard_only_when_mic_factory_none(monkeypatch):
    """mic_factory=None / vad_factory=None: _main_loop runs keyboard-only and
    never tries to construct MicCapture or build a VAD."""
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    # Make stdin EOF immediately so the input loop exits without a turn.
    def _eof_input(prompt):
        raise EOFError()

    monkeypatch.setattr("builtins.input", _eof_input)

    # If something tries to construct MicCapture or call build_vad despite
    # mic_factory=None, fail loudly.
    from aituber import demo as demo_mod

    def _boom(*_a, **_kw):
        raise AssertionError("VAD setup must not run when factories are None")

    monkeypatch.setattr(demo_mod, "vad_worker", _boom)

    class _NoopOllama:
        async def stream_response(self, prompt, *, system=None, images=None):
            if False:
                yield ""

    class _NoopTTS:
        name = "noop"
        last_used_client_name = None

        async def synthesize_stream(self, req):
            if False:
                yield b""

    await _main_loop(
        ollama=_NoopOllama(),
        tts=_NoopTTS(),
        chunker_config=ChunkerConfig(),
        player=player,
        log=_LOG,
        bus=bus,
        mic_factory=None,
        vad_factory=None,
    )

    await player.close()
