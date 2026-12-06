"""Phase 3.1: YouTube Live Chat integration tests.

Drives ``_main_loop`` directly with a stub ``YouTubeLiveChatStream``-compatible
producer and asserts:

1. ``:reply`` REPL command pops the queue head and fires a comment reply
   through ``run_turn`` (verifies the prompt template name-injection for
   first-seen viewers).
2. ``:reply`` on an empty queue logs a WARN and leaves a subsequent normal
   turn working (= the queue path doesn't break the typed-turn path).
3. ``comment_dispatcher`` auto-fires a queued comment when turn/vision/comment
   are all idle and the silence + cooldown gates have passed.
4. ``barge_in_dispatcher`` cancels an in-flight comment reply when
   ``VAD_INTERRUPT`` is published on the bus (Q3β: ホスト声で止まる).

Each test uses an input-gate pattern (``asyncio.run_coroutine_threadsafe``
inside the ``input()`` stub thread) to keep the REPL loop blocked until the
test assertions can run on the main coroutine.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from datetime import datetime

import pytest

from aituber.audio.player import InterruptibleMemoryAudioPlayer
from aituber.comments.filter import CommentFilter, CommentFilterConfig
from aituber.comments.queue import CommentQueue
from aituber.comments.youtube_stream import LiveComment
from aituber.core.bus import EventBus
from aituber.core.events import AppEvent, EventType
from aituber.demo import _main_loop
from aituber.tts.chunker import ChunkerConfig


_LOG = logging.getLogger("test.demo.youtube")


class _StubChatStream:
    """Duck-typed YouTubeLiveChatStream replacement.

    Tests push LiveComments via ``push()``; the ``comments()`` async iterator
    yields them in order, blocks on ``asyncio.Queue.get`` between pushes, and
    terminates when ``stop()`` is called (= sentinel None).
    """

    poll_interval_min_sec = 0.0

    def __init__(self) -> None:
        self._q: asyncio.Queue[LiveComment | None] = asyncio.Queue()

    def push(self, comment: LiveComment) -> None:
        self._q.put_nowait(comment)

    async def stop(self) -> None:
        await self._q.put(None)

    async def comments(self) -> AsyncIterator[LiveComment]:
        while True:
            c = await self._q.get()
            if c is None:
                return
            yield c


class _SpyTTS:
    name = "spy"
    last_used_client_name = None

    async def synthesize_stream(self, req):
        await asyncio.sleep(0)
        yield b"FAKEAUDIO"


def _make_comment(
    *,
    channel_id: str = "UC_VIEWER",
    name: str = "alice",
    text: str = "お疲れ様",
    msg_id: str = "MSG1",
) -> LiveComment:
    return LiveComment(
        message_id=msg_id,
        author_channel_id=channel_id,
        author_display_name=name,
        display_message=text,
        published_at=datetime.fromtimestamp(0),
    )


# ---------------------------------------------------------------------------
# 1. :reply command pops queue head + injects name into prompt (first seen)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_reply_command_pops_queue_and_fires_with_first_seen_prompt(
    monkeypatch,
):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    chat_stream = _StubChatStream()
    queue = CommentQueue(max_size=5)
    cfilter = CommentFilter(CommentFilterConfig())

    chat_stream.push(_make_comment(name="alice", text="お疲れ様"))

    main_loop = asyncio.get_running_loop()
    first_input_gate = asyncio.Event()
    eof_gate = asyncio.Event()

    ollama_calls: list[dict] = []

    class _Ollama:
        async def stream_response(self, prompt, *, system=None, images=None):
            ollama_calls.append({"prompt": prompt, "images": images})
            await asyncio.sleep(0)
            yield "返信"

    def _stub_input(prompt):
        if not hasattr(_stub_input, "_yielded"):
            _stub_input._yielded = True  # type: ignore[attr-defined]
            asyncio.run_coroutine_threadsafe(
                first_input_gate.wait(), main_loop
            ).result()
            return ":reply"
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), main_loop).result()
        raise EOFError()

    monkeypatch.setattr("builtins.input", _stub_input)

    main_task = asyncio.create_task(
        _main_loop(
            ollama=_Ollama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            chat_stream=chat_stream,  # type: ignore[arg-type]
            comment_queue=queue,
            comment_filter=cfilter,
            comment_silence_sec=0.0,
            comment_cooldown_sec=0.0,
        )
    )

    try:
        # Wait for comment_worker to drain chat_stream into the queue.
        for _ in range(100):
            if queue.size() > 0:
                break
            await asyncio.sleep(0.01)
        assert queue.size() == 1

        # Release :reply input.
        first_input_gate.set()
        # Wait for the comment-reply LLM call.
        for _ in range(100):
            if ollama_calls:
                break
            await asyncio.sleep(0.01)
        assert len(ollama_calls) == 1
        prompt = ollama_calls[0]["prompt"]
        assert "alice" in prompt, f"viewer name should appear in first-seen prompt: {prompt!r}"
        assert "お疲れ様" in prompt
        assert ollama_calls[0]["images"] is None  # text-only
    finally:
        eof_gate.set()
        await chat_stream.stop()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(main_task, timeout=2.0)
        if not main_task.done():
            main_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await main_task
        await player.close()


# ---------------------------------------------------------------------------
# 2. :reply on empty queue → WARN, normal turn still works
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_reply_on_empty_queue_warns_and_normal_turn_runs(
    monkeypatch, caplog
):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    chat_stream = _StubChatStream()  # no comments pushed
    queue = CommentQueue(max_size=5)
    cfilter = CommentFilter(CommentFilterConfig())

    inputs = iter([":reply", "hello", EOFError()])

    def _stub_input(prompt):
        nxt = next(inputs)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    monkeypatch.setattr("builtins.input", _stub_input)

    ollama_calls: list[dict] = []

    class _Ollama:
        async def stream_response(self, prompt, *, system=None, images=None):
            ollama_calls.append({"prompt": prompt})
            await asyncio.sleep(0)
            yield "hi"

    with caplog.at_level(logging.WARNING, logger="test.demo.youtube"):
        try:
            await _main_loop(
                ollama=_Ollama(),
                tts=_SpyTTS(),
                chunker_config=ChunkerConfig(),
                player=player,
                log=_LOG,
                bus=bus,
                mic_factory=None,
                vad_factory=None,
                chat_stream=chat_stream,  # type: ignore[arg-type]
                comment_queue=queue,
                comment_filter=cfilter,
                # Long enough that auto-dispatcher won't fire during this test.
                comment_silence_sec=10.0,
                comment_cooldown_sec=10.0,
            )
        finally:
            await chat_stream.stop()
            await player.close()

    assert any(
        "queue is empty" in rec.message.lower() for rec in caplog.records
    ), f"expected warn for empty queue, got: {[r.message for r in caplog.records]}"
    # Normal turn ran exactly once (= the "hello" input).
    assert len(ollama_calls) == 1
    assert ollama_calls[0]["prompt"] == "hello"


# ---------------------------------------------------------------------------
# 3. comment_dispatcher auto-fires when idle + silence + cooldown gates pass
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_dispatcher_auto_fires_when_idle(monkeypatch):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    chat_stream = _StubChatStream()
    queue = CommentQueue(max_size=5)
    cfilter = CommentFilter(CommentFilterConfig())

    chat_stream.push(_make_comment(name="bob", text="auto fire", msg_id="A1"))

    main_loop = asyncio.get_running_loop()
    eof_gate = asyncio.Event()

    ollama_calls: list[dict] = []

    class _Ollama:
        async def stream_response(self, prompt, *, system=None, images=None):
            ollama_calls.append({"prompt": prompt})
            await asyncio.sleep(0)
            yield "hi"

    def _stub_input(prompt):
        # Block forever on the first input until the test signals end.
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), main_loop).result()
        raise EOFError()

    monkeypatch.setattr("builtins.input", _stub_input)

    main_task = asyncio.create_task(
        _main_loop(
            ollama=_Ollama(),
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            chat_stream=chat_stream,  # type: ignore[arg-type]
            comment_queue=queue,
            comment_filter=cfilter,
            comment_silence_sec=0.0,
            comment_cooldown_sec=0.0,
        )
    )

    try:
        # Dispatcher polls every 100ms; give it ~5 ticks to notice the queue.
        for _ in range(200):
            if ollama_calls:
                break
            await asyncio.sleep(0.01)
        assert len(ollama_calls) == 1, "dispatcher should auto-fire one reply"
        assert "bob" in ollama_calls[0]["prompt"]
    finally:
        eof_gate.set()
        await chat_stream.stop()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(main_task, timeout=2.0)
        if not main_task.done():
            main_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await main_task
        await player.close()


# ---------------------------------------------------------------------------
# 4. VAD_INTERRUPT cancels in-flight comment reply (Q3β host-speech barge-in)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_vad_interrupt_cancels_comment_reply(monkeypatch, caplog):
    bus = EventBus()
    player = InterruptibleMemoryAudioPlayer(stream_id="test", bus=bus)
    await player.start()

    chat_stream = _StubChatStream()
    queue = CommentQueue(max_size=5)
    cfilter = CommentFilter(CommentFilterConfig())

    chat_stream.push(_make_comment(name="carol", text="slow reply", msg_id="A2"))

    main_loop = asyncio.get_running_loop()
    eof_gate = asyncio.Event()

    class _SlowOllama:
        def __init__(self) -> None:
            self.calls = 0
            self.gate = asyncio.Event()

        async def stream_response(self, prompt, *, system=None, images=None):
            self.calls += 1
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                raise
            yield "slow"

    ollama = _SlowOllama()

    def _stub_input(prompt):
        asyncio.run_coroutine_threadsafe(eof_gate.wait(), main_loop).result()
        raise EOFError()

    monkeypatch.setattr("builtins.input", _stub_input)

    main_task = asyncio.create_task(
        _main_loop(
            ollama=ollama,
            tts=_SpyTTS(),
            chunker_config=ChunkerConfig(),
            player=player,
            log=_LOG,
            bus=bus,
            mic_factory=None,
            vad_factory=None,
            chat_stream=chat_stream,  # type: ignore[arg-type]
            comment_queue=queue,
            comment_filter=cfilter,
            comment_silence_sec=0.0,
            comment_cooldown_sec=10.0,
        )
    )

    try:
        with caplog.at_level(logging.INFO, logger="test.demo.youtube"):
            # Wait for the slow comment reply to be in flight.
            for _ in range(200):
                if ollama.calls >= 1:
                    break
                await asyncio.sleep(0.01)
            assert ollama.calls == 1, "comment reply LLM should be in flight"

            # Publish VAD_INTERRUPT on the bus → barge_in_dispatcher should
            # cancel the in-flight comment reply.
            await bus.publish(AppEvent.make(EventType.VAD_INTERRUPT, "test"))

            # Wait for the cancellation log line.
            for _ in range(200):
                if any(
                    "cancelling for vad interrupt" in r.message.lower()
                    or "cancelling for vad_interrupt" in r.message.lower()
                    for r in caplog.records
                ):
                    break
                await asyncio.sleep(0.01)
            assert any(
                "cancelling for vad" in r.message.lower()
                for r in caplog.records
            ), f"expected vad-interrupt cancel log, got: {[r.message for r in caplog.records]}"
    finally:
        ollama.gate.set()
        eof_gate.set()
        await chat_stream.stop()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(main_task, timeout=2.0)
        if not main_task.done():
            main_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await main_task
        await player.close()
