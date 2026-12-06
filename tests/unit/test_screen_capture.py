"""Unit tests for ScreenCapturer + build_screen_capture(config) factory + encoder.

These tests stub ``mss.mss()`` so they run without macOS Screen Recording
permission and on any OS. Pillow encode runs for real (small fake image), since
the JPEG SOI marker check is part of what we want to verify.
"""
from __future__ import annotations

import logging
import sys
from unittest.mock import MagicMock, patch

import pytest


class _StubConfig:
    """Minimal AppConfig substitute compatible with build_screen_capture lookups."""

    def __init__(self, raw):
        self._raw = raw

    def get(self, *keys, default=None):
        cur = self._raw
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur


def _make_mss_mock(width: int = 16, height: int = 16):
    """Build a MagicMock that emulates mss.MSS() context manager.

    Returns a tuple of (mss.MSS class mock, sct instance mock) so callers can
    inspect both call counts and monitor lookups.
    """
    sct = MagicMock()
    sct.monitors = [
        {"left": 0, "top": 0, "width": width, "height": height},  # [0]: virtual
        {"left": 0, "top": 0, "width": width, "height": height},  # [1]: primary
    ]
    grabbed = MagicMock()
    grabbed.size = (width, height)
    grabbed.rgb = b"\x10\x20\x30" * (width * height)  # arbitrary non-zero RGB
    sct.grab.return_value = grabbed
    cm = MagicMock()
    cm.__enter__.return_value = sct
    cm.__exit__.return_value = False
    cls = MagicMock(return_value=cm)
    return cls, sct


def test_capture_returns_jpeg_bytes():
    """capture_jpeg() goes mss.grab → PIL.Image → JPEG bytes (SOI 0xFFD8)."""
    from aituber.screen.capture import CaptureConfig, ScreenCapturer

    mss_cls, _sct = _make_mss_mock()
    fake_mss_mod = MagicMock()
    fake_mss_mod.MSS = mss_cls

    with patch.dict(sys.modules, {"mss": fake_mss_mod}):
        capturer = ScreenCapturer(CaptureConfig(monitor_index=1, jpeg_quality=70))
        jpeg = capturer.capture_jpeg()

    assert isinstance(jpeg, bytes)
    assert len(jpeg) > 0
    # JPEG Start-Of-Image marker
    assert jpeg[:2] == b"\xff\xd8"


def test_build_screen_capture_returns_none_on_import_error(monkeypatch, caplog):
    """mss が import できなかったら None + WARN ログ (graceful)."""
    from aituber.screen import capture as capture_mod

    # Force `import mss` inside build_screen_capture to ImportError.
    monkeypatch.setitem(sys.modules, "mss", None)
    cfg = _StubConfig({"screen": {"enabled": True}})

    with caplog.at_level(logging.WARNING, logger=capture_mod.log.name):
        result = capture_mod.build_screen_capture(cfg)

    assert result is None
    assert any(
        "screen capture unavailable" in rec.message and "vision disabled" in rec.message
        for rec in caplog.records
    )


def test_build_screen_capture_disabled_returns_none():
    """screen.enabled=false → factory は静かに None を返す (WARN なし)."""
    from aituber.screen.capture import build_screen_capture

    cfg = _StubConfig({"screen": {"enabled": False}})
    assert build_screen_capture(cfg) is None


def test_jpeg_to_base64_no_data_url_prefix():
    """Ollama 互換性回帰防止: data URL prefix が付かないこと."""
    from aituber.screen.encoder import jpeg_to_base64

    fake_jpeg = b"\xff\xd8\xff\xe0\x00\x10JFIF"  # JPEG-ish bytes
    encoded = jpeg_to_base64(fake_jpeg)

    assert isinstance(encoded, str)
    assert not encoded.startswith("data:")
    assert not encoded.startswith("data:image/")
    # Should be pure ASCII base64 (alphanum + / + + + =)
    assert encoded.isascii()


@pytest.mark.asyncio
async def test_capture_jpeg_async_runs_in_thread():
    """capture_jpeg_async() must call capture_jpeg under asyncio.to_thread.

    We assert the async wrapper returns the same bytes the sync method would.
    """
    from aituber.screen.capture import CaptureConfig, ScreenCapturer

    mss_cls, _sct = _make_mss_mock()
    fake_mss_mod = MagicMock()
    fake_mss_mod.MSS = mss_cls

    with patch.dict(sys.modules, {"mss": fake_mss_mod}):
        capturer = ScreenCapturer(CaptureConfig(monitor_index=1, jpeg_quality=70))
        jpeg = await capturer.capture_jpeg_async()

    assert isinstance(jpeg, bytes)
    assert jpeg[:2] == b"\xff\xd8"
