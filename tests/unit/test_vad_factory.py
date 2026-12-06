"""Unit tests for build_vad(config) factory.

Covers the three branches that determine production behavior:
- silero requested + import OK → SileroVADAdapter
- silero requested + ImportError → graceful EnergyVAD fallback + WARN log
- energy requested → never tries silero

Uses monkeypatch.setitem(sys.modules, ...) to control whether ``silero_vad``
imports succeed, regardless of which extras are installed.
"""
from __future__ import annotations

import logging
import sys
import types

import pytest


class _StubConfig:
    """Minimal AppConfig substitute compatible with build_vad's lookups."""

    def __init__(self, raw):
        self._raw = raw

    def get(self, *keys, default=None):
        cur = self._raw
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur


def _install_silero_ok(monkeypatch):
    silero_mod = types.ModuleType("silero_vad")
    torch_mod = types.ModuleType("torch")
    silero_mod.load_silero_vad = lambda: object()
    torch_mod.from_numpy = lambda arr: arr
    monkeypatch.setitem(sys.modules, "silero_vad", silero_mod)
    monkeypatch.setitem(sys.modules, "torch", torch_mod)


def _install_silero_missing(monkeypatch):
    # Removing the modules forces ImportError on `from silero_vad import ...`
    monkeypatch.setitem(sys.modules, "silero_vad", None)


def test_build_vad_silero_success(monkeypatch):
    from aituber.audio.vad import SileroVADAdapter, build_vad

    _install_silero_ok(monkeypatch)
    cfg = _StubConfig({"audio": {"vad": {"provider": "silero"}}})
    vad = build_vad(cfg)
    assert isinstance(vad, SileroVADAdapter)


def test_build_vad_silero_import_error_falls_back(monkeypatch, caplog):
    from aituber.audio.vad import EnergyVAD, build_vad

    _install_silero_missing(monkeypatch)
    cfg = _StubConfig({"audio": {"vad": {"provider": "silero", "threshold": 0.018}}})

    with caplog.at_level(logging.WARNING, logger="aituber.audio.vad"):
        vad = build_vad(cfg)

    assert isinstance(vad, EnergyVAD)
    assert any(
        "silero-vad unavailable" in rec.message and "EnergyVAD" in rec.message
        for rec in caplog.records
    )


def test_build_vad_provider_energy_skips_silero(monkeypatch):
    """provider=energy なら silero をいっさい試さず即 EnergyVAD."""
    from aituber.audio.vad import EnergyVAD, build_vad

    # Even if silero would import successfully, provider=energy forces fallback.
    _install_silero_ok(monkeypatch)
    cfg = _StubConfig(
        {"audio": {"vad": {"provider": "energy", "threshold": 0.025, "interrupt_min_speech_ms": 200}}}
    )
    vad = build_vad(cfg)
    assert isinstance(vad, EnergyVAD)
    assert vad.config.threshold == pytest.approx(0.025)
    assert vad.config.min_speech_ms == 200
