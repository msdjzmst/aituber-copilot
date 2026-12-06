"""Wheel installs have no config/ or assets/ tree next to the process.

An explicit missing --config path is an error. Omitting --config, or asking
for the shipped filler path when that file is absent, uses the packaged copies.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest


def test_explicit_missing_config_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["aituber-copilot", "--config", "missing.yaml", "--init-db"])
    from aituber.main import main

    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code not in (0, None)


def test_omitted_config_in_empty_dir_loads_packaged_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    from aituber.core.config import load_app_config

    cfg = load_app_config(None)
    assert cfg.get("app", "stream_id") == "local-test"
    assert cfg.get("tts", "primary") == "aivis_local"


def test_missing_default_filler_path_uses_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    from aituber.filler.library import FillerLibrary

    lib = FillerLibrary.load("assets/fillers/fillers.example.json")
    assert "normal_thinking_001" in lib.by_id


def test_packaged_copies_match_repo_files() -> None:
    import importlib.resources

    settings = (
        importlib.resources.files("aituber.resources")
        .joinpath("settings.example.yaml")
        .read_text(encoding="utf-8")
    )
    fillers = (
        importlib.resources.files("aituber.resources")
        .joinpath("fillers.example.json")
        .read_text(encoding="utf-8")
    )
    assert settings == Path("config/settings.example.yaml").read_text(encoding="utf-8")
    assert fillers == Path("assets/fillers/fillers.example.json").read_text(encoding="utf-8")


def test_explicit_missing_filler_path_still_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    from aituber.filler.library import FillerLibrary

    with pytest.raises(FileNotFoundError):
        FillerLibrary.load("assets/fillers/custom.json")
