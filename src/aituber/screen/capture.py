from __future__ import annotations

import asyncio
import io
import logging
from dataclasses import dataclass

# PIL は capture_jpeg / capture_jpeg_async 内で lazy import する
# (build_screen_capture の ImportError 経路を機能させるため)。
from .ring_buffer import ScreenFrame


log = logging.getLogger(__name__)


@dataclass(slots=True)
class CaptureConfig:
    monitor_index: int = 1
    jpeg_quality: int = 70


class ScreenCapturer:
    def __init__(self, config: CaptureConfig | None = None) -> None:
        self.config = config or CaptureConfig()

    def capture_jpeg(self) -> bytes:
        import mss
        from PIL import Image
        # mss>=10 で `mss.mss` は deprecated、 `mss.MSS` に統一。 古い mss<10
        # でも `MSS` は同名で存在するので互換性は維持される。
        with mss.MSS() as sct:
            monitor = sct.monitors[self.config.monitor_index]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.rgb)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=self.config.jpeg_quality)
            return buf.getvalue()

    async def capture_jpeg_async(self) -> bytes:
        """Off-load grab + Pillow JPEG encode to a worker thread.

        4K Retina capture + Q70 JPEG runs ~50–200 ms; running it inline blocks
        the asyncio loop long enough to delay mic frame consumption (= queue
        full warnings) and any concurrent TTS streaming.
        """
        return await asyncio.to_thread(self.capture_jpeg)


def build_screen_capture(config, *, log_: logging.Logger | None = None) -> ScreenCapturer | None:
    """Construct a ScreenCapturer from app config, or return ``None`` gracefully.

    Returns ``None`` when:
    - ``screen.enabled`` is false (caller wants vision off)
    - ``mss`` or ``Pillow`` is not importable (dev env without OS dependencies)

    Mirrors :func:`aituber.audio.vad.build_vad`: a single factory returns either
    a working capturer or ``None``, leaving the caller to decide whether the
    feature stays available for this session.
    """
    logger = log_ or log
    enabled = bool(config.get("screen", "enabled", default=False))
    if not enabled:
        return None
    try:
        import mss  # type: ignore[import-not-found]  # noqa: F401
        from PIL import Image as _PILImage  # noqa: F401
    except ImportError as exc:
        logger.warning(
            "[WARN] screen capture unavailable (%s), vision disabled",
            str(exc) or "(no message)",
        )
        return None
    monitor_index = int(config.get("screen", "monitor_index", default=1))
    jpeg_quality = int(config.get("screen", "jpeg_quality", default=70))
    return ScreenCapturer(
        CaptureConfig(monitor_index=monitor_index, jpeg_quality=jpeg_quality)
    )
