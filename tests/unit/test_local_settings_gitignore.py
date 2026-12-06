"""Local settings.yaml holds API keys. It must not be committable.

config/settings.example.yaml stays tracked. That file has empty secret fields.
"""
from __future__ import annotations

from pathlib import Path


def test_local_settings_yaml_is_gitignored() -> None:
    text = Path(".gitignore").read_text(encoding="utf-8")
    ignored = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    assert "config/settings.yaml" in ignored
    assert "config/settings.example.yaml" not in ignored
