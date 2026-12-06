"""Phase 1 demo entry point.

Wires Ollama (local LLM) → JapaneseResponseChunker → AivisSpeech Local Engine →
sounddevice into a stdin-driven REPL that proves the realtime audio pipeline
end-to-end. ``python -m aituber.demo`` is the only way to launch it.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import aiohttp

from aituber.audio.mic import FRAME_MS, MicCapture
from aituber.audio.player import AudioPlayer, RealtimeSoundDevicePlayer
from aituber.audio.vad import build_vad
from aituber.brain.emotion_parser import EmotionCooldown, EmotionTagExtractor
from aituber.brain.base import BrainClient
from aituber.brain.local_llm import OllamaClient
from aituber.brain.xai_llm import DEFAULT_XAI_MODEL, XAIClient
from aituber.comments.filter import CommentFilter, CommentFilterConfig
from aituber.comments.queue import CommentQueue
from aituber.comments.youtube_auth import YouTubeAuth, load_oauth_access_token
from aituber.comments.youtube_stream import (
    LiveChatEnded,
    LiveComment,
    QuotaExceeded,
    YouTubeLiveChatStream,
    credential_from_env,
    resolve_live_chat_id_from_video,
)
from aituber.core.bus import EventBus
from aituber.core.config import AppConfig, ConfigNotFoundError, load_app_config
from aituber.core.events import AppEvent, EventType
from aituber.filler.library import FillerLibrary
from aituber.filler.policy import FillerPolicy
from aituber.filler.prerender import PrerenderedFillers, prerender_fillers
from aituber.screen.capture import ScreenCapturer, build_screen_capture
from aituber.screen.encoder import jpeg_to_base64
from aituber.tts.base import TTSClient, TTSRequest
from aituber.tts.chunker import ChunkerConfig, JapaneseResponseChunker
from aituber.tts.factory import build_tts_router
from aituber.tts.router import TTSRouter
from aituber.vtube.vts_client import VTSConfig, VTubeStudioClient


log = logging.getLogger("aituber.demo")


# Phase 2.5: 既定の vision コメント指示。 config.vision.prompt が指定されない時に使う。
# 配信向け: 30〜60 文字 / カジュアル / コードや UI の細部は無視。
DEFAULT_VISION_PROMPT = (
    "あなたは VTuber の AI 配信パートナーです。 視聴者向けにカジュアルな日本語で、"
    "画面に映っているものについて 1〜2 文 (合計 30〜60 文字) で観察コメントしてください。"
    " コードや UI の細部は無視し、 視聴者がパッと見て楽しい話題のみ拾ってください。"
    " タグや記号は使わず、 自然な話し言葉で。"
)


# Phase 3.1: comment reply prompt templates. Both formatted with `viewer_name`
# and `comment_text`. config.youtube.comment_prompt_first_seen / _returning が
# 指定されない時のフォールバック default。
DEFAULT_COMMENT_PROMPT_FIRST_SEEN = (
    "視聴者の {viewer_name} さんから初コメントです:\n"
    "「{comment_text}」\n"
    "名前を呼んで親しみやすく 1〜2 文 (合計 30〜60 文字) で返答してください。"
)
DEFAULT_COMMENT_PROMPT_RETURNING = (
    "視聴者からのコメント:\n"
    "「{comment_text}」\n"
    "自然に 1〜2 文 (合計 30〜60 文字) で応答してください。 名前は呼ばなくて OK。"
)
DEFAULT_COMMENT_PROMPT_PAID = (
    "視聴者の {viewer_name} さんから {event_label} です"
    "{amount_clause}。\n"
    "メッセージ: 「{comment_text}」\n"
    "名前を呼んで感謝を伝え、 1〜2 文 (合計 30〜60 文字) で返答してください。"
)


async def _check_ollama(base_url: str, model: str) -> None:
    timeout = aiohttp.ClientTimeout(total=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(f"{base_url}/api/tags") as resp:
            resp.raise_for_status()
            data = await resp.json()
    names = [m.get("name") for m in data.get("models", [])]
    if model not in names:
        raise RuntimeError(
            f"Ollama at {base_url} does not have model {model!r}. "
            f"Available: {names}. Run `ollama pull {model}` and retry."
        )
    log.info("[INFO] Ollama OK (model=%s)", model)


def _build_xai(config: AppConfig, *, temperature: float) -> XAIClient:
    return XAIClient(
        base_url=str(config.get("xai", "base_url", default="https://api.x.ai/v1")),
        model=str(config.get("xai", "model", default=DEFAULT_XAI_MODEL)),
        timeout_sec=float(config.get("xai", "timeout_sec", default=30)),
        temperature=temperature,
    )


async def _check_tts_router(router: TTSRouter) -> None:
    """Warm up every client in the router and report which engines are alive.

    Router-level ``warmup()`` iterates every client; missing engines log WARN
    but do not abort startup as long as at least one client (typically dummy)
    succeeds. Aborts only if every client fails.
    """
    await router.warmup()


async def _warmup_llm_pipeline(ollama: BrainClient) -> None:
    """Pre-fire one stream so the first user-facing turn doesn't pay
    Ollama's model-load cost. Observed cold start: ~4s for gemma4:e2b on
    Apple Silicon — that's the dominant share of the first-turn latency
    until this is run.
    """

    t0 = time.monotonic()
    token_count = 0
    async for _ in ollama.stream_response("0"):
        token_count += 1
    log.info(
        "[INFO] Ollama warmup done (%dms, %d tokens discarded)",
        (time.monotonic() - t0) * 1000,
        token_count,
    )


async def _warmup_tts_pipeline(router: TTSRouter, *, extra: dict[str, float]) -> None:
    """Pre-fire one tiny synthesis through the router so the user-facing first
    turn doesn't pay AivisSpeech's cold-start cost. The audio bytes are
    discarded — we just need the engine's worker pool, model weights, and
    aiohttp connection pool warm. After this, ``last_used_client_name``
    reflects which engine actually answered the warmup.
    """

    t0 = time.monotonic()
    chunk_count = 0
    async for _ in router.synthesize_stream(TTSRequest(text="あ", extra=dict(extra))):
        chunk_count += 1
    log.info(
        "[INFO] TTS warmup done (%dms, %d chunks discarded, used=%s)",
        (time.monotonic() - t0) * 1000,
        chunk_count,
        router.last_used_client_name,
    )


def _check_sounddevice() -> None:
    import sounddevice as sd

    info = sd.query_devices(kind="output")
    log.info("[INFO] sounddevice OK (output device=%s)", info["name"])


async def _connect_vtube_studio(
    config: AppConfig, log: logging.Logger
) -> VTubeStudioClient | None:
    """Connect to VTube Studio Plugin API and authenticate.

    Returns the connected client on success, or ``None`` if anything fails —
    the demo continues without VTS integration in that case (graceful
    degradation). Lipsync is handled by VTS via BlackHole, so we never call
    ``set_mouth_open()`` or ``inject_parameters()`` from here.
    """

    vts_cfg = VTSConfig(
        websocket_url=config.get("vtube", "websocket_url", default="ws://127.0.0.1:8001"),
        plugin_name=config.get("vtube", "plugin_name", default="AItuber Controller"),
        developer=config.get("vtube", "developer", default="local"),
        token_path=config.get("vtube", "token_path", default="./data/vtube_studio_token.txt"),
    )
    auth_timeout = float(config.get("vtube", "auth_timeout_sec", default=30))

    log.info("[INFO] VTube Studio connecting to %s ...", vts_cfg.websocket_url)
    had_token = bool(vts_cfg.token_path) and Path(vts_cfg.token_path).exists()
    if not had_token:
        log.info(
            "[INFO] VTube Studio: requesting authentication token (approve in VTS UI within %ds)",
            int(auth_timeout),
        )

    vts = VTubeStudioClient(vts_cfg)
    try:
        await vts.connect(auth_timeout_sec=auth_timeout)
    except Exception as e:  # noqa: BLE001 — startup wiring, surface to operator and continue
        # Token request times out as TimeoutError() with empty str() — include the
        # exception type so the operator can tell timeout from APIError from refused
        # connection at a glance.
        log.warning(
            "[WARN] VTube Studio connection failed: %s: %s (continuing without VTS)",
            type(e).__name__,
            str(e) or "(no message)",
        )
        with contextlib.suppress(Exception):
            await vts.close()
        return None

    if not had_token:
        log.info("[INFO] VTube Studio: token saved to %s", vts_cfg.token_path)
    log.info("[INFO] VTube Studio: authenticated as plugin %r", vts_cfg.plugin_name)

    try:
        hotkeys = await vts.list_hotkeys()
        log.info("[INFO] VTube Studio: %d hotkeys available", len(hotkeys))
        for hk in hotkeys:
            log.info(
                "        - %s (%s: %s)",
                hk.get("hotkeyID"),
                hk.get("type"),
                hk.get("name"),
            )
    except Exception as e:  # noqa: BLE001
        log.warning("[WARN] VTube Studio: could not list hotkeys: %s", e)

    return vts


async def _fire_idle_filler(
    *,
    policy: FillerPolicy,
    prerendered: PrerenderedFillers,
    player: AudioPlayer,
    log: logging.Logger,
) -> None:
    """Idle-time filler trigger called from ``vad_worker`` after the host has
    been silent for ``idle_silence_sec``.

    Independent from ``run_turn``'s ``fire_filler`` closure so the turn-internal
    path stays 100% backward-compatible. ``CancelledError`` propagates so demo
    teardown can stop a running filler; other exceptions are swallowed with a
    WARN so a filler glitch never breaks the outer event loop.
    """

    decision = policy.decide(
        action="general_talk",
        comedy_mode="assist",
        expected_latency_ms=policy.min_expected_latency_ms + 300,
        answer_first_chunk_ready=False,
        state="idle",
    )
    log.info("[FILLER] idle decision=%s", decision.reason)
    if not decision.should_play or decision.clip is None:
        return
    bytes_list = prerendered.get(decision.clip.id)
    if not bytes_list:
        log.info("[FILLER] %s skipped (not pre-rendered)", decision.clip.id)
        return
    log.info(
        "[FILLER] idle playing %s (%dms)",
        decision.clip.id,
        decision.clip.duration_ms,
    )
    policy.record_used(decision.clip)

    async def gen() -> AsyncIterator[bytes]:
        for b in bytes_list:
            yield b

    try:
        player.reset()
        await player.play_stream(gen(), label=f"idle_filler:{decision.clip.id}")
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — idle filler must not break the loop
        log.warning(
            "[WARN] idle filler playback failed: %s: %s",
            type(exc).__name__,
            str(exc) or "(no message)",
        )


async def _fire_vision_comment(
    *,
    screen: ScreenCapturer,
    vision_llm: BrainClient,
    chunker_config: ChunkerConfig,
    tts: TTSClient,
    player: AudioPlayer,
    log: logging.Logger,
    tts_extra: dict[str, float] | None,
    vision_prompt: str,
    last_vision_at: list[float],
) -> None:
    """Capture the screen, hand the JPEG to the vision LLM, and stream the
    spoken reply through the existing run_turn pipeline.

    Phase 2.5 reuses run_turn so chunker / TTS / player / interrupt paths stay
    identical; only the LLM request differs (images=[base64]). Emotion / filler
    are deliberately suppressed: vision comments are short observations, not
    affect-laden monologue, and adding a filler before a 3–5s vision response
    feels off (the filler would rush in before the vision answer is ready).

    ``last_vision_at[0]`` is updated on success so the cooldown check in
    ``vad_worker`` can suppress the next idle vision burst.
    """
    try:
        jpeg = await screen.capture_jpeg_async()
        b64 = await asyncio.to_thread(jpeg_to_base64, jpeg)
        log.info(
            "[VISION] capture %dKB jpeg, calling vision LLM", len(jpeg) // 1024
        )
        await run_turn(
            vision_prompt,
            ollama=vision_llm,
            tts=tts,
            chunker=JapaneseResponseChunker(chunker_config),
            player=player,
            log=log,
            tts_extra=tts_extra,
            system_prompt=None,  # vision_prompt 自体に instruction が入っている
            vts=None,
            emotion_hotkeys=None,
            emotion_cooldown=None,
            filler_policy=None,
            prerendered_fillers=None,
            images=[b64],
        )
        last_vision_at[0] = time.monotonic()
        log.info("[VISION] comment done")
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — vision must not break the loop
        log.warning(
            "[WARN] vision comment failed: %s: %s",
            type(exc).__name__,
            str(exc) or "(no message)",
        )


async def _fire_comment_reply(
    *,
    comment: LiveComment,
    is_first_seen: bool,
    ollama: BrainClient,
    chunker_config: ChunkerConfig,
    tts: TTSClient,
    player: AudioPlayer,
    log: logging.Logger,
    tts_extra: dict[str, float] | None,
    vts: VTubeStudioClient | None,
    emotion_hotkeys: dict[str, str] | None,
    emotion_cooldown: EmotionCooldown | None,
    filler_policy: FillerPolicy | None,
    prerendered_fillers: PrerenderedFillers | None,
    filler_min_latency_ms: int,
    comment_prompt_first_seen: str,
    comment_prompt_returning: str,
    comment_prompt_paid: str,
    last_comment_at: list[float],
) -> None:
    """Stream a YouTube comment / Super Chat reply through run_turn.

    Paid and membership events use ``comment_prompt_paid``. Otherwise the
    prompt alternates by ``is_first_seen``. ``last_comment_at[0]`` updates on
    success so ``comment_dispatcher`` can enforce cooldown.
    """
    if comment.is_paid_or_member_event:
        event_label = {
            "superChatEvent": "スーパーチャット",
            "superStickerEvent": "スーパーステッカー",
            "newSponsorEvent": "メンバー加入",
            "memberMilestoneChatEvent": "メンバー継続",
            "membershipGiftingEvent": "メンバーシップギフト",
            "giftMembershipReceivedEvent": "ギフトメンバー受取",
        }.get(comment.message_type, comment.message_type)
        amount_clause = (
            f"（金額 {comment.amount_display}）" if comment.amount_display else ""
        )
        prompt = comment_prompt_paid.format(
            viewer_name=comment.author_display_name,
            comment_text=comment.display_message or "（メッセージなし）",
            event_label=event_label,
            amount_clause=amount_clause,
            amount_display=comment.amount_display or "",
        )
    else:
        template = comment_prompt_first_seen if is_first_seen else comment_prompt_returning
        prompt = template.format(
            viewer_name=comment.author_display_name,
            comment_text=comment.display_message,
        )
    log.info(
        "[COMMENT] reply start: from=%s first_seen=%s paid=%s type=%s text=%r",
        comment.author_display_name,
        is_first_seen,
        comment.is_paid_or_member_event,
        comment.message_type,
        (comment.display_message or comment.amount_display or "")[:40],
    )
    try:
        await run_turn(
            prompt,
            ollama=ollama,
            tts=tts,
            chunker=JapaneseResponseChunker(chunker_config),
            player=player,
            log=log,
            tts_extra=tts_extra,
            system_prompt=None,
            vts=vts,
            emotion_hotkeys=emotion_hotkeys,
            emotion_cooldown=emotion_cooldown,
            filler_policy=filler_policy,
            prerendered_fillers=prerendered_fillers,
            filler_min_latency_ms=filler_min_latency_ms,
        )
        last_comment_at[0] = time.monotonic()
        log.info("[COMMENT] reply done")
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — comment must not break the loop
        log.warning(
            "[WARN] comment reply failed: %s: %s",
            type(exc).__name__,
            str(exc) or "(no message)",
        )


async def comment_worker(
    *,
    chat_stream: YouTubeLiveChatStream,
    comment_filter: CommentFilter,
    queue: CommentQueue,
    bus: EventBus,
    stream_id: str,
    log: logging.Logger,
) -> None:
    """Phase 3.1: drive the YouTube live-chat poller.

    Pushes accepted comments onto ``queue`` and publishes ``YOUTUBE_COMMENT``
    on the bus for telemetry. ``LiveChatEnded`` and ``QuotaExceeded`` cause a
    graceful exit (demo continues without youtube). ``CancelledError`` is
    re-raised so demo teardown can stop the worker.
    """
    try:
        async for comment in chat_stream.comments():
            if not comment_filter.accept(comment):
                continue
            await queue.put(comment)
            await bus.publish(AppEvent.make(EventType.YOUTUBE_COMMENT, stream_id))
            log.info(
                "[YOUTUBE] queued: %r from %s (queue size=%d)",
                comment.display_message[:40],
                comment.author_display_name,
                queue.size(),
            )
    except asyncio.CancelledError:
        raise
    except LiveChatEnded:
        log.info("[YOUTUBE] live chat ended, comment_worker exiting")
    except QuotaExceeded:
        log.error(
            "[YOUTUBE] quota exceeded, comment_worker exiting (will not retry)"
        )
    except Exception as exc:  # noqa: BLE001 — must not break demo
        log.warning(
            "[WARN] comment_worker failed: %s: %s",
            type(exc).__name__,
            str(exc) or "(no message)",
        )


async def comment_dispatcher(
    *,
    queue: CommentQueue,
    bus: EventBus,
    turn_holder: dict[str, "asyncio.Task[None] | None"],
    vision_holder: dict[str, "asyncio.Task[None] | None"],
    comment_holder: dict[str, "asyncio.Task[None] | None"],
    last_comment_at: list[float],
    comment_silence_sec: float,
    comment_cooldown_sec: float,
    fire_comment_kwargs: dict,
    log: logging.Logger,
) -> None:
    """Phase 3.1: poll once every 100 ms and fire ``_fire_comment_reply`` when
    all gates pass:

    1. ``queue`` has at least one pending comment
    2. None of turn/vision/comment holders are alive
    3. AI is not currently speaking (= no PLAYBACK_START since last END)
    4. ``comment_silence_sec`` elapsed since last voice activity (= AI playback
       end or VAD interrupt). Default 0.5s avoids reading a comment the moment
       the host pauses for breath.
    5. ``comment_cooldown_sec`` elapsed since last successful reply

    The comment is popped (= advances seen_users) only when all gates pass, so
    transient blockers don't waste the head-of-queue.
    """
    sub = bus.subscribe()
    last_voice_end = time.monotonic()
    is_voice_active = False

    async def event_pump() -> None:
        nonlocal last_voice_end, is_voice_active
        while True:
            ev = await sub.get()
            if ev.type == EventType.PLAYBACK_START:
                is_voice_active = True
            elif ev.type in (EventType.PLAYBACK_END, EventType.PLAYBACK_STOP):
                is_voice_active = False
                last_voice_end = time.monotonic()
            elif ev.type == EventType.VAD_INTERRUPT:
                # Host speech started; reset the silence timer conservatively.
                # We don't get a "speech end" event from VAD, so the next
                # silence check will require comment_silence_sec from now.
                last_voice_end = time.monotonic()

    pump_task = asyncio.create_task(event_pump(), name="demo.comment.pump")
    try:
        while True:
            await asyncio.sleep(0.1)
            if queue.is_empty():
                continue
            if any(
                (h.get("task") is not None and not h["task"].done())  # type: ignore[union-attr]
                for h in (turn_holder, vision_holder, comment_holder)
            ):
                continue
            if is_voice_active:
                continue
            now = time.monotonic()
            if now - last_voice_end < comment_silence_sec:
                continue
            if now - last_comment_at[0] < comment_cooldown_sec:
                continue
            popped = await queue.pop_with_user_state()
            if popped is None:
                continue
            comment, is_first = popped
            ctask = asyncio.create_task(
                _fire_comment_reply(
                    comment=comment,
                    is_first_seen=is_first,
                    **fire_comment_kwargs,
                ),
                name="demo.comment.auto",
            )
            comment_holder["task"] = ctask

            def _clear(done_task: "asyncio.Task[None]") -> None:
                if comment_holder.get("task") is done_task:
                    comment_holder["task"] = None

            ctask.add_done_callback(_clear)
    finally:
        pump_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump_task
        bus.unsubscribe(sub)


async def barge_in_dispatcher(
    *,
    bus: EventBus,
    turn_holder: dict[str, "asyncio.Task[None] | None"],
    vision_holder: dict[str, "asyncio.Task[None] | None"],
    comment_holder: dict[str, "asyncio.Task[None] | None"],
    player: AudioPlayer,
    log: logging.Logger,
) -> None:
    """Phase 3.1: VAD-driven barge-in for vision/comment fire-and-forget tasks.

    The main loop already handles barge-in for normal turns via its
    ``{turn_task, intr_task}`` wait body. But vision and comment run as
    fire-and-forget — when ``_main_loop`` is blocked on stdin, nothing is
    awaiting ``interrupt_event``. This worker bridges that gap by listening to
    ``VAD_INTERRUPT`` events and cancelling vision/comment directly.

    Turn cancellation is left to the main loop so we don't double-cancel.
    """
    sub = bus.subscribe()
    try:
        while True:
            ev = await sub.get()
            if ev.type != EventType.VAD_INTERRUPT:
                continue
            turn = turn_holder.get("task")
            if turn is not None and not turn.done():
                # Main loop's wait body owns the turn cancel path.
                continue
            for kind, holder in (("vision", vision_holder), ("comment", comment_holder)):
                t = holder.get("task")
                if t is not None and not t.done():
                    log.info("[%s] cancelling for vad_interrupt", kind.upper())
                    await player.stop_now(f"vad_interrupt_{kind}")
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await t
                    holder["task"] = None
    finally:
        bus.unsubscribe(sub)


async def _preempt_other_speech_tasks(
    *,
    except_kind: str,
    turn_holder: dict[str, "asyncio.Task[None] | None"],
    vision_holder: dict[str, "asyncio.Task[None] | None"],
    comment_holder: dict[str, "asyncio.Task[None] | None"],
    player: AudioPlayer,
    log: logging.Logger,
    reason: str,
) -> None:
    """Phase 3.1: cancel every non-``except_kind`` speech holder and reset the
    player so ``except_kind`` can take the audio device.

    ``player.stop_now`` is called at most once (regardless of how many holders
    are alive) to keep the Phase 2.4 sticky-stop semantics simple. After all
    cancels complete, ``player.reset()`` clears the sticky flag so the new
    speech task's first chunk doesn't auto-abort.
    """
    holders = {
        "turn": turn_holder,
        "vision": vision_holder,
        "comment": comment_holder,
    }
    targets = [(k, h) for k, h in holders.items() if k != except_kind]
    any_alive = any(
        (h.get("task") is not None and not h["task"].done())  # type: ignore[union-attr]
        for _, h in targets
    )
    if any_alive:
        await player.stop_now(reason)
    reason_human = reason.replace("_", " ")
    for kind, holder in targets:
        task = holder.get("task")
        if task is not None and not task.done():
            log.info("[%s] %s, cancelling %s", kind.upper(), reason_human, kind)
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
            holder["task"] = None
    # Always reset, even when nothing was alive: a previous turn may have been
    # interrupted via VAD or Ctrl+C, leaving the player's sticky-stop flag set.
    # Without this reset, the next speech task's first chunk would auto-abort.
    player.reset()


async def vad_worker(
    *,
    mic,
    vad,
    bus: EventBus,
    player: AudioPlayer,
    interrupt_event: asyncio.Event,
    get_turn_task: Callable[[], "asyncio.Task[None] | None"],
    policy: FillerPolicy | None,
    prerendered: PrerenderedFillers | None,
    idle_silence_sec: float,
    interrupt_hangover_ms: int,
    stream_id: str,
    log: logging.Logger,
    # Phase 2.5: vision options. All optional so the Phase 2.4 callers stay
    # source-compatible. Vision fires only when both ``screen`` and
    # ``vision_llm`` are wired.
    screen: ScreenCapturer | None = None,
    vision_llm: BrainClient | None = None,
    vision_silence_sec: float = 16.0,
    vision_cooldown_sec: float = 60.0,
    vision_prompt: str = "",
    chunker_config: ChunkerConfig | None = None,
    tts: TTSClient | None = None,
    tts_extra: dict[str, float] | None = None,
    vision_holder: dict[str, "asyncio.Task[None] | None"] | None = None,
    last_vision_at: list[float] | None = None,
) -> None:
    """Single source of truth for host-driven AI control.

    Three responsibilities:

    1. Subscribe to ``EventBus`` PLAYBACK_START/END/STOP and track
       ``is_ai_speaking`` with a hangover window. This is **only** used to
       prevent ``silence_ms`` from accumulating while the AI is talking — so
       idle filler doesn't fire the instant the AI finishes a sentence.
    2. Read mic frames; on ``interrupt_min_speech_ms`` (handled inside the
       VAD) continuous speech, set ``interrupt_event`` (re-using the existing
       Ctrl+C path), call ``policy.note_interrupt`` to keep idle filler silent
       for ``global_cooldown_sec`` afterwards, and publish ``VAD_INTERRUPT``
       for telemetry. **The interrupt fires regardless of whether the AI is
       speaking** — this is the whole point of barge-in. Self-feedback is the
       operator's job (physical mic / headphones); see Phase 2.4 docs.
    3. On ``idle_silence_sec`` of pure silence with no active turn, fire idle
       filler as a fire-and-forget task (cleanup handled by demo teardown).
    """

    sub = bus.subscribe()
    is_ai_speaking = False
    hangover_until: float | None = None
    silence_ms = 0
    # Phase 2.5: separate accumulator for vision so an idle filler firing at 8s
    # doesn't reset the path to a vision comment. Reset only on host/AI speech.
    vision_silence_ms = 0
    vision_enabled = (
        screen is not None
        and vision_llm is not None
        and vision_holder is not None
        and last_vision_at is not None
        and chunker_config is not None
        and tts is not None
        and vision_prompt
    )
    idle_tasks: set[asyncio.Task[None]] = set()

    async def event_pump() -> None:
        nonlocal is_ai_speaking, hangover_until
        while True:
            ev = await sub.get()
            if ev.type == EventType.PLAYBACK_START:
                is_ai_speaking = True
                hangover_until = None
            elif ev.type in (EventType.PLAYBACK_END, EventType.PLAYBACK_STOP):
                hangover_until = time.monotonic() + interrupt_hangover_ms / 1000

    pump_task = asyncio.create_task(event_pump(), name="demo.vad.pump")
    try:
        async for frame in mic.frames():
            now = time.monotonic()
            if hangover_until is not None and now >= hangover_until:
                is_ai_speaking = False
                hangover_until = None

            speaking = vad.is_speech(frame, chunk_ms=FRAME_MS)
            if speaking:
                silence_ms = 0
                vision_silence_ms = 0
                log.info("[VAD] host speaking, interrupting")
                interrupt_event.set()
                if policy is not None:
                    policy.note_interrupt()
                await bus.publish(
                    AppEvent.make(EventType.VAD_INTERRUPT, stream_id)
                )
                # Same continuous utterance must not retrigger.
                vad.reset()
            elif is_ai_speaking:
                # AI is talking; ignore VAD's "user silent" verdict so we don't
                # accumulate silence and fire idle filler the moment AI ends.
                silence_ms = 0
                vision_silence_ms = 0
            else:
                silence_ms += FRAME_MS
                vision_silence_ms += FRAME_MS
                turn = get_turn_task()
                turn_idle = turn is None or turn.done()
                if (
                    turn_idle
                    and policy is not None
                    and prerendered is not None
                    and len(prerendered) > 0
                    and silence_ms >= idle_silence_sec * 1000
                ):
                    silence_ms = 0  # avoid retriggering on the next frame
                    log.info(
                        "[VAD] idle silence %.1fs, firing filler", idle_silence_sec
                    )
                    idle_task = asyncio.create_task(
                        _fire_idle_filler(
                            policy=policy,
                            prerendered=prerendered,
                            player=player,
                            log=log,
                        ),
                        name="demo.vad.idle_filler",
                    )
                    idle_tasks.add(idle_task)
                    idle_task.add_done_callback(idle_tasks.discard)
                # Phase 2.5: long-silence vision comment. Independent counter +
                # cooldown so vision doesn't pile on top of idle filler.
                if (
                    vision_enabled
                    and turn_idle
                    and (
                        vision_holder["task"] is None  # type: ignore[index]
                        or vision_holder["task"].done()  # type: ignore[union-attr]
                    )
                    and vision_silence_ms >= vision_silence_sec * 1000
                    and time.monotonic() - last_vision_at[0]  # type: ignore[index]
                    >= vision_cooldown_sec
                ):
                    vision_silence_ms = 0
                    log.info(
                        "[VAD] idle silence %.1fs, firing vision comment",
                        vision_silence_sec,
                    )
                    vtask = asyncio.create_task(
                        _fire_vision_comment(
                            screen=screen,  # type: ignore[arg-type]
                            vision_llm=vision_llm,  # type: ignore[arg-type]
                            chunker_config=chunker_config,  # type: ignore[arg-type]
                            tts=tts,  # type: ignore[arg-type]
                            player=player,
                            log=log,
                            tts_extra=tts_extra,
                            vision_prompt=vision_prompt,
                            last_vision_at=last_vision_at,  # type: ignore[arg-type]
                        ),
                        name="demo.vad.vision",
                    )
                    vision_holder["task"] = vtask  # type: ignore[index]
                    idle_tasks.add(vtask)
                    vtask.add_done_callback(idle_tasks.discard)

                    def clear_if_current(done_task: asyncio.Task[None]) -> None:
                        if vision_holder["task"] is done_task:  # type: ignore[index]
                            vision_holder["task"] = None  # type: ignore[index]

                    vtask.add_done_callback(clear_if_current)
    finally:
        # Cancel any in-flight idle fillers so they can't outlive the worker
        # and touch a closed player after demo teardown.
        for task in list(idle_tasks):
            if not task.done():
                task.cancel()
        if idle_tasks:
            await asyncio.gather(*idle_tasks, return_exceptions=True)
        pump_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump_task
        bus.unsubscribe(sub)


async def run_turn(
    prompt: str,
    *,
    ollama: BrainClient,
    tts: TTSClient,
    chunker: JapaneseResponseChunker,
    player: AudioPlayer,
    log: logging.Logger,
    tts_extra: dict[str, float] | None = None,
    system_prompt: str | None = None,
    vts: VTubeStudioClient | None = None,
    emotion_hotkeys: dict[str, str] | None = None,
    emotion_cooldown: EmotionCooldown | None = None,
    filler_policy: FillerPolicy | None = None,
    prerendered_fillers: PrerenderedFillers | None = None,
    filler_min_latency_ms: int = 700,
    filler_action: str = "general_talk",
    filler_mode: str = "assist",
    images: list[str] | None = None,
) -> None:
    """Run one turn: LLM → chunker → TTS → player.

    The four stages run as independent asyncio tasks so the second sentence's
    TTS synthesis can begin while the first is still being played out. When a
    filler is configured, ``llm_worker`` watches the LLM's first delta against
    a timeout; if it's slow, a filler clip starts playing in parallel while
    the LLM continues to drain into a queue, so the answer's first chunk is
    not delayed by the filler's own playback time.
    """
    # One reset per utterance, after the previous stop has finished.
    # play_stream must not clear the sticky flag, or the interrupted
    # utterance's later chunks would resume.
    player.reset()

    text_q: asyncio.Queue[str | None] = asyncio.Queue()
    audio_q: asyncio.Queue[list[bytes] | None] = asyncio.Queue()
    t_start = time.monotonic()
    extra = dict(tts_extra or {})
    extractor = EmotionTagExtractor()
    mapping = emotion_hotkeys or {}
    filler_task: asyncio.Task[None] | None = None

    async def fire_emotion(emo: str) -> None:
        if vts is None or not mapping:
            return
        if emotion_cooldown is not None and not emotion_cooldown.should_fire(emo):
            log.info("[EMOTION] %s skipped (cooldown)", emo)
            return
        if emo not in mapping:
            log.info("[EMOTION] %s ignored (not in emotion_hotkeys)", emo)
            return
        try:
            await vts.set_expression_by_emotion(emo, mapping=mapping)
            log.info("[EMOTION] triggered %s -> hotkey %s", emo, mapping[emo])
        except Exception as e:  # noqa: BLE001 — graceful: never break a turn over VTS
            log.warning(
                "[WARN] emotion trigger failed: %s: %s",
                type(e).__name__,
                str(e) or "(no message)",
            )

    async def fire_filler() -> None:
        """Decide → record → play. Catches its own exceptions so the LLM
        worker (which only fire-and-forgets this task) never sees them."""
        if (
            filler_policy is None
            or prerendered_fillers is None
            or len(prerendered_fillers) == 0
        ):
            return
        decision = filler_policy.decide(
            action=filler_action,
            comedy_mode=filler_mode,
            # Answer hasn't arrived yet, so quote a latency above the policy's
            # min threshold (otherwise the policy would refuse on its own
            # latency check).
            expected_latency_ms=filler_min_latency_ms + 300,
            answer_first_chunk_ready=False,
            state="idle",
        )
        log.info("[FILLER] decision=%s", decision.reason)
        if not decision.should_play or decision.clip is None:
            return
        bytes_list = prerendered_fillers.get(decision.clip.id)
        if not bytes_list:
            log.info("[FILLER] %s skipped (not pre-rendered)", decision.clip.id)
            return
        log.info("[FILLER] playing %s (%dms)", decision.clip.id, decision.clip.duration_ms)
        filler_policy.record_used(decision.clip)

        async def gen() -> AsyncIterator[bytes]:
            for b in bytes_list:
                yield b

        try:
            await player.play_stream(gen(), label=f"filler:{decision.clip.id}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — never break a turn over filler playback
            log.warning(
                "[WARN] filler playback failed: %s: %s",
                type(exc).__name__,
                str(exc) or "(no message)",
            )

    async def llm_worker() -> None:
        nonlocal filler_task
        t_llm_start = time.monotonic()
        first_token_logged = False
        first_chunk_logged = False

        async def push_clean(text: str) -> None:
            nonlocal first_chunk_logged
            if not text:
                return
            for ck in chunker.feed(text):
                if not first_chunk_logged:
                    log.info(
                        "[LLM] first chunk in %.0fms",
                        (time.monotonic() - t_llm_start) * 1000,
                    )
                    first_chunk_logged = True
                log.info('[CHUNK] "%s"', ck)
                await text_q.put(ck)

        async def process_delta(delta: str) -> None:
            nonlocal first_token_logged
            if not first_token_logged and delta:
                log.info("[LLM] first token in %.0fms", (time.monotonic() - t_llm_start) * 1000)
                first_token_logged = True
            clean, emotions = extractor.feed(delta)
            for emo in emotions:
                await fire_emotion(emo)
            await push_clean(clean)

        # END is a sentinel; using object() avoids any value collision with
        # legitimate stream output (str) or exception instances.
        END: object = object()
        q: asyncio.Queue[object] = asyncio.Queue()
        stream = ollama.stream_response(prompt, system=system_prompt, images=images)

        async def drain_stream() -> None:
            try:
                async for delta in stream:
                    await q.put(delta)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — surface to main loop via queue
                await q.put(exc)
            finally:
                await q.put(END)

        drain_task = asyncio.create_task(drain_stream(), name="demo.llm.drain")
        filler_enabled = (
            filler_policy is not None
            and prerendered_fillers is not None
            and len(prerendered_fillers) > 0
        )

        try:
            # First-delta gate: only wait with timeout when filler is enabled.
            # When disabled we save an asyncio round-trip and behave exactly
            # like the pre-Phase-2.3 path.
            if filler_enabled:
                try:
                    item = await asyncio.wait_for(
                        q.get(), timeout=filler_min_latency_ms / 1000
                    )
                except asyncio.TimeoutError:
                    filler_task = asyncio.create_task(fire_filler(), name="demo.filler")
                    item = await q.get()
            else:
                item = await q.get()

            while item is not END:
                if isinstance(item, BaseException):
                    raise item
                assert isinstance(item, str)
                await process_delta(item)
                item = await q.get()

            # drain finished normally; flush any partial state.
            tail = extractor.flush()
            await push_clean(tail)
            for ck in chunker.finish():
                log.info('[CHUNK] "%s"', ck)
                await text_q.put(ck)
            await text_q.put(None)
        except asyncio.CancelledError:
            drain_task.cancel()
            if filler_task is not None and not filler_task.done():
                filler_task.cancel()
            await asyncio.gather(
                drain_task,
                *([filler_task] if filler_task is not None else []),
                return_exceptions=True,
            )
            raise

    async def tts_worker() -> None:
        while True:
            ck = await text_q.get()
            if ck is None:
                await audio_q.put(None)
                return
            t0 = time.monotonic()
            chunks: list[bytes] = []
            async for c in tts.synthesize_stream(TTSRequest(text=ck, extra=dict(extra))):
                chunks.append(c)
            ms = (time.monotonic() - t0) * 1000
            kb = sum(len(c) for c in chunks) / 1024
            used = getattr(tts, "last_used_client_name", None) or tts.name
            log.info("[TTS] %s synth %.0fms, %.0fKB", used, ms, kb)
            await audio_q.put(chunks)

    async def play_worker() -> None:
        chunk_id = 0
        filler_awaited = False
        while True:
            item = await audio_q.get()
            if item is None:
                return
            # Ensure the filler finishes before we start playing answer audio.
            # The realtime player serializes via its own _play_lock, but the
            # in-memory test player would otherwise pre-empt a running filler.
            # Either way, gating here makes the ordering explicit.
            if not filler_awaited and filler_task is not None:
                filler_awaited = True
                try:
                    await filler_task
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 — filler failure must not block the answer
                    pass
            chunk_id += 1
            suffix = " (queued)" if chunk_id > 1 else ""
            log.info("[AUDIO] playback_start chunk_id=%d%s", chunk_id, suffix)

            buf = item

            async def gen() -> AsyncIterator[bytes]:
                for b in buf:
                    yield b

            await player.play_stream(gen(), label=f"chunk-{chunk_id}")
            log.info("[AUDIO] playback_end chunk_id=%d", chunk_id)

    workers = [
        asyncio.create_task(llm_worker(), name="demo.llm"),
        asyncio.create_task(tts_worker(), name="demo.tts"),
        asyncio.create_task(play_worker(), name="demo.play"),
    ]
    try:
        await asyncio.gather(*workers)
        log.info("[AUDIO] turn complete (total %.0fms)", (time.monotonic() - t_start) * 1000)
    except asyncio.CancelledError:
        for w in workers:
            if not w.done():
                w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        raise
    except Exception:
        for w in workers:
            if not w.done():
                w.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        raise


async def _main_loop(
    *,
    ollama: BrainClient,
    tts: TTSClient,
    chunker_config: ChunkerConfig,
    player: AudioPlayer,
    log: logging.Logger,
    bus: EventBus,
    tts_extra: dict[str, float] | None = None,
    system_prompt: str | None = None,
    vts: VTubeStudioClient | None = None,
    emotion_hotkeys: dict[str, str] | None = None,
    emotion_cooldown_sec: float = 3.0,
    filler_policy: FillerPolicy | None = None,
    prerendered_fillers: PrerenderedFillers | None = None,
    filler_min_latency_ms: int = 700,
    mic_factory: Callable[[], "MicCapture"] | None = None,
    vad_factory: Callable[[], object] | None = None,
    idle_silence_sec: float = 8.0,
    interrupt_hangover_ms: int = 200,
    stream_id: str = "demo",
    screen: ScreenCapturer | None = None,
    vision_llm: BrainClient | None = None,
    vision_silence_sec: float = 16.0,
    vision_cooldown_sec: float = 60.0,
    vision_prompt: str = DEFAULT_VISION_PROMPT,
    # Phase 3.1: YouTube Live Chat ingest. All optional so existing tests stay
    # source-compatible; comment plumbing only activates when chat_stream is
    # non-None.
    chat_stream: YouTubeLiveChatStream | None = None,
    comment_queue: CommentQueue | None = None,
    comment_filter: CommentFilter | None = None,
    comment_silence_sec: float = 0.5,
    comment_cooldown_sec: float = 5.0,
    comment_filler_enabled: bool = False,
    comment_prompt_first_seen: str = DEFAULT_COMMENT_PROMPT_FIRST_SEEN,
    comment_prompt_returning: str = DEFAULT_COMMENT_PROMPT_RETURNING,
    comment_prompt_paid: str = DEFAULT_COMMENT_PROMPT_PAID,
) -> None:
    interrupt_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    loop.add_signal_handler(signal.SIGINT, interrupt_event.set)

    log.info(
        "[INFO] Ready. Type a message and press Enter. Ctrl+C to interrupt, Ctrl+D to quit."
    )

    cooldown = (
        EmotionCooldown(cooldown_sec=emotion_cooldown_sec)
        if vts is not None and emotion_hotkeys
        else None
    )

    # Phase 2.4: optional mic + VAD background worker. Both factories must be
    # provided to enable; failures during setup degrade to keyboard-only mode.
    mic = None
    vad_task: asyncio.Task[None] | None = None
    turn_holder: dict[str, "asyncio.Task[None] | None"] = {"task": None}
    # Phase 2.5: vision-comment task (set by :vision REPL command or vad_worker
    # long-silence path). Tracked separately from turn_holder so user-initiated
    # turns can pre-empt a running vision call symmetrically.
    vision_holder: dict[str, "asyncio.Task[None] | None"] = {"task": None}
    last_vision_at: list[float] = [0.0]
    # Phase 3.1: comment-reply task (set by :reply REPL command or
    # comment_dispatcher when turn_idle + silence + cooldown gates pass).
    comment_holder: dict[str, "asyncio.Task[None] | None"] = {"task": None}
    last_comment_at: list[float] = [0.0]
    comment_worker_task: asyncio.Task[None] | None = None
    comment_dispatcher_task: asyncio.Task[None] | None = None
    barge_in_task: asyncio.Task[None] | None = None

    # Build the fire-comment kwargs once; reused by :reply REPL command and
    # comment_dispatcher's auto path. emotion_hotkeys / vts are passed through
    # so comment replies trigger expression hotkeys just like normal turns.
    fire_comment_kwargs: dict = {
        "ollama": ollama,
        "chunker_config": chunker_config,
        "tts": tts,
        "player": player,
        "log": log,
        "tts_extra": tts_extra,
        "vts": vts,
        "emotion_hotkeys": emotion_hotkeys,
        "emotion_cooldown": cooldown,
        "filler_policy": filler_policy if comment_filler_enabled else None,
        "prerendered_fillers": prerendered_fillers if comment_filler_enabled else None,
        "filler_min_latency_ms": filler_min_latency_ms,
        "comment_prompt_first_seen": comment_prompt_first_seen,
        "comment_prompt_returning": comment_prompt_returning,
        "comment_prompt_paid": comment_prompt_paid,
        "last_comment_at": last_comment_at,
    }

    def remember_vision_task(task: "asyncio.Task[None]") -> None:
        vision_holder["task"] = task

        def clear_if_current(done_task: "asyncio.Task[None]") -> None:
            if vision_holder.get("task") is done_task:
                vision_holder["task"] = None

        task.add_done_callback(clear_if_current)

    if mic_factory is not None and vad_factory is not None:
        try:
            # Build VAD first so silero's ~500 ms model load doesn't fill the
            # mic queue (size=8 frames = 256 ms) before vad_worker starts
            # consuming. As a side effect, an ImportError or model-load
            # failure here also avoids opening the audio device unnecessarily.
            vad = vad_factory()
            mic = mic_factory()
            await mic.start()
            vad_task = asyncio.create_task(
                vad_worker(
                    mic=mic,
                    vad=vad,
                    bus=bus,
                    player=player,
                    interrupt_event=interrupt_event,
                    get_turn_task=lambda: turn_holder["task"],
                    policy=filler_policy,
                    prerendered=prerendered_fillers,
                    idle_silence_sec=idle_silence_sec,
                    interrupt_hangover_ms=interrupt_hangover_ms,
                    stream_id=stream_id,
                    log=log,
                    screen=screen,
                    vision_llm=vision_llm,
                    vision_silence_sec=vision_silence_sec,
                    vision_cooldown_sec=vision_cooldown_sec,
                    vision_prompt=vision_prompt,
                    chunker_config=chunker_config,
                    tts=tts,
                    tts_extra=tts_extra,
                    vision_holder=vision_holder,
                    last_vision_at=last_vision_at,
                ),
                name="demo.vad",
            )
        except Exception as exc:  # noqa: BLE001 — graceful: VAD is non-fatal
            log.warning(
                "[WARN] mic/VAD setup failed: %s: %s (keyboard-only)",
                type(exc).__name__,
                str(exc) or "(no message)",
            )
            if mic is not None:
                with contextlib.suppress(Exception):
                    await mic.stop()
            mic = None
            vad_task = None

    # Screen comments and YouTube replies both run outside the typed-turn
    # wait. The interrupt subscription has to exist for --vision alone.
    barge_in_task = asyncio.create_task(
        barge_in_dispatcher(
            bus=bus,
            turn_holder=turn_holder,
            vision_holder=vision_holder,
            comment_holder=comment_holder,
            player=player,
            log=log,
        ),
        name="demo.barge_in",
    )

    # Phase 3.1: YouTube live-chat plumbing. The worker and dispatcher spin up
    # only when chat_stream is wired.
    if (
        chat_stream is not None
        and comment_queue is not None
        and comment_filter is not None
    ):
        comment_worker_task = asyncio.create_task(
            comment_worker(
                chat_stream=chat_stream,
                comment_filter=comment_filter,
                queue=comment_queue,
                bus=bus,
                stream_id=stream_id,
                log=log,
            ),
            name="demo.comment.worker",
        )
        comment_dispatcher_task = asyncio.create_task(
            comment_dispatcher(
                queue=comment_queue,
                bus=bus,
                turn_holder=turn_holder,
                vision_holder=vision_holder,
                comment_holder=comment_holder,
                last_comment_at=last_comment_at,
                comment_silence_sec=comment_silence_sec,
                comment_cooldown_sec=comment_cooldown_sec,
                fire_comment_kwargs=fire_comment_kwargs,
                log=log,
            ),
            name="demo.comment.dispatcher",
        )

    try:
        while True:
            try:
                line = await asyncio.to_thread(input, "> ")
            except EOFError:
                print()
                break
            stripped = line.strip()
            if not stripped:
                interrupt_event.clear()
                continue

            # Phase 2.5: manual vision command (`:vision` / `/vision`) — capture
            # the screen and run a vision-LLM comment instead of a normal turn.
            if stripped in (":vision", "/vision"):
                if screen is None or vision_llm is None:
                    log.warning(
                        "[WARN] vision unavailable (screen=%s, vision_llm=%s)",
                        screen is not None,
                        vision_llm is not None,
                    )
                    continue
                vtask_existing = vision_holder.get("task")
                if vtask_existing is not None and not vtask_existing.done():
                    log.info("[VISION] already in flight, ignoring command")
                    continue
                # Pre-empt any running normal turn / comment reply so the
                # vision response gets the player to itself.
                await _preempt_other_speech_tasks(
                    except_kind="vision",
                    turn_holder=turn_holder,
                    vision_holder=vision_holder,
                    comment_holder=comment_holder,
                    player=player,
                    log=log,
                    reason="vision_command",
                )
                # Re-check: vad_worker may have raced ahead and started a new
                # vision task between the preempt above and the create_task
                # below. (Unlikely on a 16s silence threshold, but cheap.)
                vtask_existing = vision_holder.get("task")
                if vtask_existing is not None and not vtask_existing.done():
                    log.info("[VISION] already in flight, ignoring command")
                    continue
                interrupt_event.clear()
                vtask = asyncio.create_task(
                    _fire_vision_comment(
                        screen=screen,
                        vision_llm=vision_llm,
                        chunker_config=chunker_config,
                        tts=tts,
                        player=player,
                        log=log,
                        tts_extra=tts_extra,
                        vision_prompt=vision_prompt,
                        last_vision_at=last_vision_at,
                    ),
                    name="demo.vision.cmd",
                )
                remember_vision_task(vtask)
                continue

            # Phase 3.1: `:queue` REPL command — print the live-chat queue
            # contents for debugging without consuming any items.
            if stripped == ":queue":
                if comment_queue is None:
                    log.warning(
                        "[YOUTUBE] queue not available (youtube disabled)"
                    )
                    continue
                snap = comment_queue.snapshot()
                if not snap:
                    log.info("[YOUTUBE] queue empty")
                else:
                    log.info("[YOUTUBE] queue (%d items):", len(snap))
                    for i, c in enumerate(snap, 1):
                        log.info(
                            "  %d. %s: %r",
                            i,
                            c.author_display_name,
                            c.display_message[:60],
                        )
                continue

            # Phase 3.1: `:reply` / `/reply` REPL command — pop the head of
            # the comment queue and fire a reply now (smoke-testing path).
            if stripped in (":reply", "/reply"):
                if comment_queue is None:
                    log.warning(
                        "[YOUTUBE] reply not available (youtube disabled)"
                    )
                    continue
                if comment_queue.is_empty():
                    log.warning("[YOUTUBE] queue is empty, nothing to reply to")
                    continue
                ctask_existing = comment_holder.get("task")
                if ctask_existing is not None and not ctask_existing.done():
                    log.info("[COMMENT] already in flight, ignoring command")
                    continue
                popped = await comment_queue.pop_with_user_state()
                if popped is None:
                    log.warning("[YOUTUBE] queue is empty, nothing to reply to")
                    continue
                comment, is_first = popped
                await _preempt_other_speech_tasks(
                    except_kind="comment",
                    turn_holder=turn_holder,
                    vision_holder=vision_holder,
                    comment_holder=comment_holder,
                    player=player,
                    log=log,
                    reason="reply_command",
                )
                interrupt_event.clear()
                ctask = asyncio.create_task(
                    _fire_comment_reply(
                        comment=comment,
                        is_first_seen=is_first,
                        **fire_comment_kwargs,
                    ),
                    name="demo.comment.cmd",
                )
                comment_holder["task"] = ctask

                def _clear_comment(done_task: "asyncio.Task[None]") -> None:
                    if comment_holder.get("task") is done_task:
                        comment_holder["task"] = None

                ctask.add_done_callback(_clear_comment)
                continue

            # Pre-empt any running vision / comment so the user's typed turn
            # wins the player.
            await _preempt_other_speech_tasks(
                except_kind="turn",
                turn_holder=turn_holder,
                vision_holder=vision_holder,
                comment_holder=comment_holder,
                player=player,
                log=log,
                reason="user_turn_starts",
            )

            interrupt_event.clear()
            log.info("[LLM] streaming...")
            chunker = JapaneseResponseChunker(chunker_config)

            turn_task = asyncio.create_task(
                run_turn(
                    line,
                    ollama=ollama,
                    tts=tts,
                    chunker=chunker,
                    player=player,
                    log=log,
                    tts_extra=tts_extra,
                    system_prompt=system_prompt,
                    vts=vts,
                    emotion_hotkeys=emotion_hotkeys,
                    emotion_cooldown=cooldown,
                    filler_policy=filler_policy,
                    prerendered_fillers=prerendered_fillers,
                    filler_min_latency_ms=filler_min_latency_ms,
                ),
                name="demo.turn",
            )
            # Hand the live task to vad_worker so it can suppress idle filler
            # while a turn is active.
            turn_holder["task"] = turn_task
            intr_task = asyncio.create_task(interrupt_event.wait(), name="demo.intr")

            done, _ = await asyncio.wait(
                {turn_task, intr_task}, return_when=asyncio.FIRST_COMPLETED
            )

            if intr_task in done and not turn_task.done():
                log.info("[INTERRUPT] stopping within 200ms")
                t0 = time.monotonic()
                await player.stop_now("user_interrupt")
                turn_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await turn_task
                log.info("[INTERRUPT] stopped in %dms", (time.monotonic() - t0) * 1000)
            else:
                intr_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await intr_task
                if turn_task.done():
                    exc = turn_task.exception()
                    if exc is not None:
                        log.error("[ERROR] turn failed: %s", exc)
    finally:
        # Cancel any in-flight comment / vision reply first; vad_task and
        # comment_dispatcher_task hold references but cancelling them before
        # the speech tasks can leave orphans (the speech tasks would touch a
        # closed player).
        ctask = comment_holder.get("task")
        if ctask is not None and not ctask.done():
            ctask.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await ctask
        vtask = vision_holder.get("task")
        if vtask is not None and not vtask.done():
            vtask.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await vtask
        # Phase 3.1: stop the comment dispatcher first (it could spawn a new
        # comment_holder on every 100ms tick), then the producer worker, then
        # the barge-in dispatcher.
        for bg in (comment_dispatcher_task, comment_worker_task, barge_in_task):
            if bg is not None:
                bg.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await bg
        if vad_task is not None:
            vad_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await vad_task
        if mic is not None:
            with contextlib.suppress(Exception):
                await mic.stop()
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.remove_signal_handler(signal.SIGINT)


def _build_system_prompt(emotion_keys: list[str]) -> str:
    """Build the LLM system prompt. When emotion hotkeys are configured we add
    a tag-usage instruction so the model annotates affect with
    ``<emotion>label</emotion>`` tokens that the runtime can extract and route
    to VTS hotkey triggers. Without VTS the prompt collapses to the historical
    one-liner so Phase 1 behavior stays identical."""

    if not emotion_keys:
        return "日本語で短く答えてください。"
    labels = ", ".join(emotion_keys)
    sample = emotion_keys[0]
    return (
        "日本語で短く答えてください。\n"
        f"感情を表現するときは <emotion>{sample}</emotion> のようにタグを文中に挟んでください。\n"
        f"利用可能な感情ラベル: {labels}\n"
        "タグ自体は読み上げに含まれないので、 タグを除いた本文だけで自然な日本語の文章になるよう書いてください。"
    )


def _build_chunker_config(config: AppConfig) -> ChunkerConfig:
    """Map the YAML-side keys (``tts.max_chars_per_chunk`` etc.) onto the
    ``ChunkerConfig`` field names so ``run_turn`` can use the dataclass directly.
    """

    return ChunkerConfig(
        max_chars=int(config.get("tts", "max_chars_per_chunk", default=45)),
        idle_flush_ms=int(config.get("tts", "flush_idle_ms", default=300)),
        first_min_chars=int(config.get("tts", "first_chunk_min_chars", default=12)),
        first_max_chars=int(config.get("tts", "first_chunk_max_chars", default=30)),
    )


async def _run(args: argparse.Namespace) -> int:
    try:
        config = load_app_config(args.config)
    except ConfigNotFoundError as exc:
        log.error("[ERROR] %s", exc)
        return 2
    bus = EventBus()

    ollama_base = config.get("local_llm", "base_url", default="http://127.0.0.1:11434")
    ollama_model = config.get("local_llm", "model", default="gemma3:4b")
    ollama_temp = float(config.get("local_llm", "temperature", default=0.2))
    ollama_timeout = float(config.get("local_llm", "timeout_sec", default=20))
    ollama_think = config.get("local_llm", "think", default=None)

    # local_llm.provider picks the conversation engine: "ollama" (local) or
    # "xai" (Grok via the xAI API, settings under the ``xai`` section).
    llm_provider = str(config.get("local_llm", "provider", default="ollama"))
    ollama: BrainClient
    if llm_provider == "xai":
        try:
            ollama = _build_xai(config, temperature=ollama_temp)
        except RuntimeError as e:
            log.error("[ERROR] xAI setup failed: %s", e)
            return 2
    else:
        ollama = OllamaClient(
            base_url=ollama_base,
            model=ollama_model,
            timeout_sec=ollama_timeout,
            temperature=ollama_temp,
            think=ollama_think,
        )
    voice = config.get("tts", "voice", default={}) or {}
    tts = build_tts_router(config)
    log.info(
        "[INFO] TTS router: primary=%s, fallbacks=%s",
        tts.primary.name,
        [c.name for c in tts.fallbacks],
    )
    player = RealtimeSoundDevicePlayer(stream_id="demo", bus=bus)
    chunker_config = _build_chunker_config(config)
    tts_extra = _build_tts_extra(voice)

    if llm_provider != "xai":
        try:
            await _check_ollama(ollama_base, ollama_model)
        except Exception as e:  # noqa: BLE001 — startup health check, surface anything to user
            log.error("[ERROR] Ollama health check failed: %s", e)
            return 2

    try:
        await _check_tts_router(tts)
    except Exception as e:  # noqa: BLE001
        log.error("[ERROR] TTS router health check failed: %s", e)
        log.error(
            "        At least one TTS engine must be reachable. "
            "Is AivisSpeech running on %s, or is `dummy` in tts.fallback_order?",
            voice.get("aivis_local_base_url", "http://127.0.0.1:10101"),
        )
        return 2

    try:
        _check_sounddevice()
    except Exception as e:  # noqa: BLE001
        log.error("[ERROR] sounddevice not available: %s", e)
        log.error("        Install with: pip install -e '.[audio]'")
        return 2

    vtube_enabled = bool(args.vtube) or bool(config.get("vtube", "enabled", default=False))
    vts: VTubeStudioClient | None = None
    if vtube_enabled:
        vts = await _connect_vtube_studio(config, log)

    emotion_hotkeys_raw = config.get("vtube", "emotion_hotkeys", default={}) or {}
    emotion_hotkeys: dict[str, str] = {
        str(k): str(v) for k, v in dict(emotion_hotkeys_raw).items()
    }
    emotion_cooldown_sec = float(config.get("vtube", "emotion_cooldown_sec", default=3))
    emotion_keys = list(emotion_hotkeys.keys()) if (vts and emotion_hotkeys) else []
    system_prompt = _build_system_prompt(emotion_keys)
    if emotion_keys:
        log.info("[INFO] system prompt: %d chars (emotions=%s)", len(system_prompt), emotion_keys)

    try:
        await _warmup_llm_pipeline(ollama)
    except Exception as e:  # noqa: BLE001
        log.warning("[WARN] Ollama warmup failed: %s (continuing)", e)

    try:
        await _warmup_tts_pipeline(tts, extra=tts_extra)
    except Exception as e:  # noqa: BLE001
        log.warning("[WARN] TTS warmup failed: %s (continuing)", e)

    filler_enabled = bool(config.get("filler", "enabled", default=False))
    filler_min_latency_ms = int(
        config.get("filler", "min_expected_latency_ms", default=700)
    )
    filler_policy: FillerPolicy | None = None
    prerendered: PrerenderedFillers | None = None
    if filler_enabled:
        try:
            library = FillerLibrary.load(
                config.get("filler", "library_path", default="assets/fillers/fillers.example.json")
            )
            filler_policy = FillerPolicy(
                library,
                min_expected_latency_ms=filler_min_latency_ms,
                global_cooldown_sec=int(
                    config.get("filler", "global_cooldown_sec", default=20)
                ),
            )
            prerendered = await prerender_fillers(library, tts, extra=tts_extra)
            if len(prerendered) == 0:
                log.warning("[WARN] Filler: no clips pre-rendered, disabling filler")
                filler_policy = None
                prerendered = None
        except Exception as e:  # noqa: BLE001 — filler setup is non-fatal
            log.warning("[WARN] Filler: setup failed: %s (continuing without filler)", e)
            filler_policy = None
            prerendered = None

    # Phase 2.4: mic + VAD factories. Both must be set for vad_worker to run.
    # mic_factory is built lazily inside _main_loop so that an open() failure
    # surfaces as a graceful degradation (keyboard-only) rather than crashing
    # demo startup.
    vad_enabled = bool(config.get("audio", "vad", "enabled", default=False))
    mic_factory: Callable[[], MicCapture] | None = None
    vad_factory: Callable[[], object] | None = None
    if vad_enabled:
        mic_device = config.get("audio", "host_mic_device", default=None)
        mic_factory = lambda: MicCapture(device=mic_device)  # noqa: E731
        vad_factory = lambda: build_vad(config)  # noqa: E731

    idle_silence_sec = float(config.get("filler", "idle_silence_sec", default=8))
    interrupt_hangover_ms = int(
        config.get("audio", "vad", "interrupt_hangover_ms", default=200)
    )
    stream_id = str(config.get("app", "stream_id", default="local-test"))

    # Phase 2.5: optional screen capture + vision LLM. CLI flag overrides
    # config so the user can flip it on without editing settings.yaml.
    vision_enabled = bool(getattr(args, "vision", False)) or bool(
        config.get("vision", "enabled", default=False)
    )
    screen: ScreenCapturer | None = None
    vision_llm: BrainClient | None = None
    vision_silence_sec = float(config.get("vision", "silence_sec", default=16.0))
    vision_cooldown_sec = float(config.get("vision", "cooldown_sec", default=60.0))
    vision_prompt = str(config.get("vision", "prompt", default=DEFAULT_VISION_PROMPT))
    if vision_enabled:
        screen = build_screen_capture(config, log_=log)
        if screen is not None:
            # Log monitor list once so the operator can verify monitor_index.
            try:
                import mss as _mss

                with _mss.MSS() as _sct:
                    log.info("[INFO] mss monitors: %s", list(_sct.monitors))
            except Exception as exc:  # noqa: BLE001 — non-fatal diagnostic
                log.warning("[WARN] mss monitors enumeration failed: %s", exc)
            vision_model = str(
                config.get("vision", "model", default=ollama_model)
            )
            vision_base_url = str(
                config.get("vision", "base_url", default=ollama_base)
            )
            vision_timeout_sec = float(
                config.get("vision", "timeout_sec", default=30.0)
            )
            vision_provider = str(config.get("vision", "provider", default=llm_provider))
            try:
                if vision_provider == "xai":
                    # Grok's non-reasoning models take images directly.
                    vision_llm = _build_xai(config, temperature=ollama_temp)
                else:
                    # think=False is hard-coded: vision comments don't benefit
                    # from the 4s thinking phase and we want first-token
                    # latency under 1s.
                    vision_llm = OllamaClient(
                        base_url=vision_base_url,
                        model=vision_model,
                        timeout_sec=vision_timeout_sec,
                        temperature=ollama_temp,
                        think=False,
                    )
                    await _check_ollama(vision_base_url, vision_model)
            except Exception as exc:  # noqa: BLE001 — vision is non-fatal
                log.warning(
                    "[WARN] vision LLM not reachable (%s), vision disabled",
                    exc,
                )
                vision_llm = None
                screen = None

    # Phase 3.1: YouTube Live Chat ingest. CLI flag overrides config so the
    # operator can flip it on without editing settings.yaml. Failures are
    # non-fatal: the demo continues without youtube comments.
    youtube_enabled = bool(getattr(args, "youtube", False)) or bool(
        config.get("youtube", "enabled", default=False)
    )
    chat_stream: YouTubeLiveChatStream | None = None
    comment_queue_obj: CommentQueue | None = None
    comment_filter_obj: CommentFilter | None = None
    comment_silence_sec = float(
        config.get("youtube", "comment_silence_sec", default=0.5)
    )
    comment_cooldown_sec = float(
        config.get("youtube", "comment_cooldown_sec", default=5.0)
    )
    comment_filler_enabled = bool(
        config.get("youtube", "comment_filler_enabled", default=False)
    )
    comment_prompt_first_seen = str(
        config.get(
            "youtube",
            "comment_prompt_first_seen",
            default=DEFAULT_COMMENT_PROMPT_FIRST_SEEN,
        )
    )
    comment_prompt_returning = str(
        config.get(
            "youtube",
            "comment_prompt_returning",
            default=DEFAULT_COMMENT_PROMPT_RETURNING,
        )
    )
    comment_prompt_paid = str(
        config.get(
            "youtube",
            "comment_prompt_paid",
            default=DEFAULT_COMMENT_PROMPT_PAID,
        )
    )
    if youtube_enabled:
        auth_mode = str(config.get("youtube", "auth_mode", default="api_key") or "api_key")
        api_key = credential_from_env(
            str(config.get("youtube", "api_key", default="") or ""),
            "YOUTUBE_API_KEY",
        )
        video_id = str(config.get("youtube", "video_id", default="") or "")
        live_chat_id_cfg = credential_from_env(
            str(config.get("youtube", "live_chat_id", default="") or ""),
            "YOUTUBE_LIVE_CHAT_ID",
        )
        youtube_auth: YouTubeAuth | None = None
        if auth_mode == "oauth":
            token_path = str(
                config.get(
                    "youtube",
                    "oauth_token_path",
                    default="./data/youtube_oauth.json",
                )
                or "./data/youtube_oauth.json"
            )
            secrets_path = str(
                config.get("youtube", "oauth_client_secrets_path", default="") or ""
            )
            try:
                access_token = load_oauth_access_token(
                    token_path=token_path,
                    client_secrets_path=secrets_path or None,
                )
                youtube_auth = YouTubeAuth(access_token=access_token)
                log.info("[YOUTUBE] auth_mode=oauth token=%s", token_path)
            except Exception as exc:  # noqa: BLE001
                log.error("[ERROR] youtube oauth failed: %s, disabling", exc)
                youtube_auth = None
        else:
            if api_key:
                youtube_auth = YouTubeAuth(api_key=api_key)
            else:
                log.error(
                    "[ERROR] youtube enabled but api_key missing, disabling"
                )
        if youtube_auth is None:
            pass
        elif not (video_id or live_chat_id_cfg):
            log.error(
                "[ERROR] youtube enabled but video_id and live_chat_id both missing, disabling"
            )
        else:
            live_chat_id: str | None = live_chat_id_cfg or None
            if live_chat_id is None:
                # 30s × 10 retries (= 5 minutes). Lets the operator launch demo
                # before pressing "Go Live" in YouTube Studio without needing
                # to restart.
                for attempt in range(10):
                    try:
                        live_chat_id = await resolve_live_chat_id_from_video(
                            video_id=video_id,
                            auth=youtube_auth,
                        )
                        if live_chat_id:
                            log.info(
                                "[YOUTUBE] resolved live_chat_id=%s (attempt %d/10)",
                                live_chat_id,
                                attempt + 1,
                            )
                            break
                        log.info(
                            "[YOUTUBE] live_chat_id not yet active "
                            "(attempt %d/10), retrying in 30s",
                            attempt + 1,
                        )
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        log.warning(
                            "[YOUTUBE] resolve failed (attempt %d/10): %s",
                            attempt + 1,
                            exc,
                        )
                    if attempt < 9:
                        await asyncio.sleep(30)
            if not live_chat_id:
                log.warning(
                    "[WARN] could not resolve live_chat_id after 10 attempts, "
                    "youtube disabled"
                )
            else:
                chat_stream = YouTubeLiveChatStream(
                    auth=youtube_auth,
                    live_chat_id=live_chat_id,
                    max_results=int(
                        config.get("youtube", "max_results", default=200)
                    ),
                    poll_interval_min_sec=float(
                        config.get("youtube", "poll_interval_min_sec", default=5.0)
                    ),
                )
                comment_queue_obj = CommentQueue(
                    max_size=int(
                        config.get("youtube", "max_queue_size", default=5)
                    )
                )
                excluded_raw = (
                    config.get("youtube", "excluded_channel_ids", default=[])
                    or []
                )
                excluded_ids = [str(x) for x in excluded_raw]
                ng_raw = config.get("youtube", "ng_words", default=[]) or []
                ng_words = [str(x) for x in ng_raw if str(x).strip()]
                comment_filter_obj = CommentFilter(
                    CommentFilterConfig(
                        excluded_channel_ids=excluded_ids,
                        max_chars=int(
                            config.get("youtube", "max_chars", default=200)
                        ),
                        ng_words=ng_words,
                    )
                )
                log.info(
                    "[INFO] YouTube comments: poll_min=%.1fs, max_queue=%d, "
                    "excluded=%d, max_chars=%d, ng_words=%d",
                    chat_stream.poll_interval_min_sec,
                    comment_queue_obj._max_size,
                    len(excluded_ids),
                    comment_filter_obj.config.max_chars,
                    len(ng_words),
                )

    await player.start()
    try:
        await _main_loop(
            ollama=ollama,
            tts=tts,
            chunker_config=chunker_config,
            player=player,
            log=log,
            bus=bus,
            tts_extra=tts_extra,
            system_prompt=system_prompt,
            vts=vts,
            emotion_hotkeys=emotion_hotkeys,
            emotion_cooldown_sec=emotion_cooldown_sec,
            filler_policy=filler_policy,
            prerendered_fillers=prerendered,
            filler_min_latency_ms=filler_min_latency_ms,
            mic_factory=mic_factory,
            vad_factory=vad_factory,
            idle_silence_sec=idle_silence_sec,
            interrupt_hangover_ms=interrupt_hangover_ms,
            stream_id=stream_id,
            screen=screen,
            vision_llm=vision_llm,
            vision_silence_sec=vision_silence_sec,
            vision_cooldown_sec=vision_cooldown_sec,
            vision_prompt=vision_prompt,
            chat_stream=chat_stream,
            comment_queue=comment_queue_obj,
            comment_filter=comment_filter_obj,
            comment_silence_sec=comment_silence_sec,
            comment_cooldown_sec=comment_cooldown_sec,
            comment_filler_enabled=comment_filler_enabled,
            comment_prompt_first_seen=comment_prompt_first_seen,
            comment_prompt_returning=comment_prompt_returning,
            comment_prompt_paid=comment_prompt_paid,
        )
    finally:
        await player.close()
        if vts is not None:
            with contextlib.suppress(Exception):
                await vts.close()
    return 0


def _build_tts_extra(voice: dict[str, object]) -> dict[str, float]:
    """Translate the YAML-side snake_case voice keys into the camelCase keys
    that AivisSpeech / VOICEVOX ``audio_query`` expects (``speedScale`` etc.).
    Only present keys are forwarded so the engine's defaults stay in effect
    when the user hasn't overridden them.
    """

    mapping = {
        "speed_scale": "speedScale",
        "pitch_scale": "pitchScale",
        "intonation_scale": "intonationScale",
        "volume_scale": "volumeScale",
        "pre_phoneme_length": "prePhonemeLength",
        "post_phoneme_length": "postPhonemeLength",
    }
    out: dict[str, float] = {}
    for snake, camel in mapping.items():
        if snake in voice:
            out[camel] = float(voice[snake])  # type: ignore[arg-type]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(prog="aituber.demo", description="AItuber Phase 1 demo")
    parser.add_argument(
        "--config",
        default=None,
        help="YAML settings path. Omit to use config/settings.example.yaml or the packaged default.",
    )
    parser.add_argument(
        "--vtube",
        action="store_true",
        help="Enable VTube Studio plugin connection (overrides vtube.enabled in config)",
    )
    parser.add_argument(
        "--vision",
        action="store_true",
        help="Enable screen capture + vision LLM (overrides vision.enabled in config)",
    )
    parser.add_argument(
        "--youtube",
        action="store_true",
        help="Enable YouTube Live Chat ingestion (overrides youtube.enabled in config)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    try:
        rc = asyncio.run(_run(args))
    except KeyboardInterrupt:
        rc = 130
    sys.exit(rc)


if __name__ == "__main__":
    main()
