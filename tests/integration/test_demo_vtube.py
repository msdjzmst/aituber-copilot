"""Phase 1.5: --vtube flag connection helper integration tests.

Verifies _connect_vtube_studio() handles both happy path (connect + auth +
list_hotkeys all succeed) and failure path (connect raises, demo continues
without VTS) without ever letting an exception escape the helper boundary.
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from aituber.core.config import AppConfig
from aituber.demo import _connect_vtube_studio


def _make_config(token_path: str | Path) -> AppConfig:
    return AppConfig(
        raw={
            "vtube": {
                "websocket_url": "ws://127.0.0.1:8001",
                "plugin_name": "AItuber Controller",
                "developer": "local",
                "token_path": str(token_path),
                "auth_timeout_sec": 30,
            }
        }
    )


def _make_mock_client(*, connect_side_effect=None, hotkeys=None) -> MagicMock:
    instance = MagicMock()
    instance.connect = AsyncMock(side_effect=connect_side_effect)
    instance.list_hotkeys = AsyncMock(return_value=list(hotkeys or []))
    instance.close = AsyncMock()
    return instance


async def test_connect_success_returns_client(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    cfg = _make_config(token_path=tmp_path / "token.txt")
    log = logging.getLogger("aituber.demo.test_success")

    mock_instance = _make_mock_client(
        hotkeys=[{"hotkeyID": "hk_smile", "type": "ToggleExpression", "name": "smile"}]
    )
    with patch("aituber.demo.VTubeStudioClient", return_value=mock_instance):
        result = await _connect_vtube_studio(cfg, log)

    assert result is mock_instance
    mock_instance.connect.assert_awaited_once_with(auth_timeout_sec=30.0)
    mock_instance.list_hotkeys.assert_awaited_once()
    msgs = [r.getMessage() for r in caplog.records]
    assert any("connecting to ws://127.0.0.1:8001" in m for m in msgs)
    assert any("authenticated as plugin" in m for m in msgs)
    assert any("1 hotkeys available" in m for m in msgs)


async def test_connect_failure_returns_none(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.WARNING)
    cfg = _make_config(token_path=tmp_path / "token.txt")
    log = logging.getLogger("aituber.demo.test_failure")

    mock_instance = _make_mock_client(connect_side_effect=RuntimeError("connection refused"))
    with patch("aituber.demo.VTubeStudioClient", return_value=mock_instance):
        result = await _connect_vtube_studio(cfg, log)

    assert result is None
    mock_instance.close.assert_awaited()
    msgs = [r.getMessage() for r in caplog.records]
    assert any(
        "VTube Studio connection failed:" in m
        and "RuntimeError" in m
        and "connection refused" in m
        and "continuing without VTS" in m
        for m in msgs
    )


async def test_token_save_logged_on_first_connect(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    token_path = tmp_path / "token.txt"
    assert not token_path.exists()
    cfg = _make_config(token_path=token_path)
    log = logging.getLogger("aituber.demo.test_first_connect")

    mock_instance = _make_mock_client()
    with patch("aituber.demo.VTubeStudioClient", return_value=mock_instance):
        await _connect_vtube_studio(cfg, log)

    msgs = [r.getMessage() for r in caplog.records]
    assert any("requesting authentication token" in m for m in msgs)
    assert any(f"token saved to {token_path}" in m for m in msgs)


async def test_existing_token_no_request_log(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    token_path = tmp_path / "token.txt"
    token_path.write_text("existing-tok-xyz", encoding="utf-8")
    cfg = _make_config(token_path=token_path)
    log = logging.getLogger("aituber.demo.test_existing_token")

    mock_instance = _make_mock_client()
    with patch("aituber.demo.VTubeStudioClient", return_value=mock_instance):
        await _connect_vtube_studio(cfg, log)

    msgs = [r.getMessage() for r in caplog.records]
    assert not any("requesting authentication token" in m for m in msgs)
    assert not any("token saved to" in m for m in msgs)
    assert any("authenticated as plugin" in m for m in msgs)
