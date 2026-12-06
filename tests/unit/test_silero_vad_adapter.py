"""Unit tests for SileroVADAdapter.

silero-vad / torch are heavy real dependencies; these tests stub them via
``monkeypatch.setitem(sys.modules, ...)`` so the suite passes regardless of
whether ``vad`` extras are installed in the environment.
"""
from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import numpy as np
import pytest


class _FakeSileroModel:
    """Callable that consumes a pre-set probability list, one per invocation."""

    def __init__(self, probs):
        self._probs = iter(probs)

    def __call__(self, tensor, sample_rate):
        out = MagicMock()
        out.item.return_value = next(self._probs)
        return out

    def reset_states(self):
        pass


def _install_fake_silero(monkeypatch, probs):
    silero_mod = types.ModuleType("silero_vad")
    torch_mod = types.ModuleType("torch")
    model = _FakeSileroModel(probs)
    silero_mod.load_silero_vad = lambda: model
    torch_mod.from_numpy = lambda arr: arr
    monkeypatch.setitem(sys.modules, "silero_vad", silero_mod)
    monkeypatch.setitem(sys.modules, "torch", torch_mod)
    return model


def _frame() -> np.ndarray:
    return np.zeros(512, dtype=np.float32)


def test_silero_load_speech_detected(monkeypatch):
    """model が threshold 以上を返すとき、 累積 ms が閾値超で初めて True."""
    from aituber.audio.vad import SileroVADAdapter

    _install_fake_silero(monkeypatch, [0.9] * 6)
    adapter = SileroVADAdapter(threshold=0.5, min_speech_ms=180)

    # 32ms × 6 = 192ms — below 180 stays False, crosses on frame 6
    results = [adapter.is_speech(_frame(), chunk_ms=32) for _ in range(6)]
    assert results[-1] is True
    assert results[0] is False  # 32ms accumulated, far below 180


def test_silero_silence_resets_counter(monkeypatch):
    """silence (prob < threshold) で counter 0 リセットされる."""
    from aituber.audio.vad import SileroVADAdapter

    # speech (32ms), speech (64ms → True), silence (reset 0), speech (32ms)
    _install_fake_silero(monkeypatch, [0.9, 0.9, 0.1, 0.9])
    adapter = SileroVADAdapter(threshold=0.5, min_speech_ms=64)

    r1 = adapter.is_speech(_frame(), chunk_ms=32)  # 32ms < 64
    r2 = adapter.is_speech(_frame(), chunk_ms=32)  # 64ms >= 64 → True
    r3 = adapter.is_speech(_frame(), chunk_ms=32)  # silence, counter to 0
    r4 = adapter.is_speech(_frame(), chunk_ms=32)  # 32ms again

    assert r1 is False
    assert r2 is True
    assert r3 is False
    assert r4 is False


def test_silero_chunk_ms_boundary(monkeypatch):
    """5 frames (160ms) は False、 6 frame 目 (192ms > 180ms) で初めて True."""
    from aituber.audio.vad import SileroVADAdapter

    _install_fake_silero(monkeypatch, [0.8] * 7)
    adapter = SileroVADAdapter(threshold=0.5, min_speech_ms=180)

    results = [adapter.is_speech(_frame(), chunk_ms=32) for _ in range(7)]
    # 32, 64, 96, 128, 160 → all False (under 180)
    assert results[:5] == [False] * 5
    # 192, 224 → True
    assert results[5] is True
    assert results[6] is True
