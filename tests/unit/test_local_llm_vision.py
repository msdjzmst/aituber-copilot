"""Unit tests for OllamaClient.stream_response vision (images) support.

Verifies the Ollama vision payload contract:
- ``messages[1]["images"]`` is a base64 ASCII string list (no data URL prefix)
- ``messages[0]`` (system) never carries images, even with images=...
- ``images=None`` keeps the payload byte-for-byte identical to the text-only
  pre-Phase-2.5 shape (so existing test_local_llm_system.py stays green)
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from aituber.brain.local_llm import OllamaClient


class _FakeResp:
    async def __aenter__(self) -> "_FakeResp":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    @property
    def content(self):
        async def _it():
            yield b'{"message": {"content": "ok"}, "done": true}\n'

        return _it()


class _FakeSession:
    last_payload: dict[str, Any] | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def post(self, url: str, *, json: dict[str, Any], **kwargs: Any) -> _FakeResp:
        type(self).last_payload = json
        return _FakeResp()


async def _drain(client: OllamaClient, **kwargs: Any) -> None:
    async for _ in client.stream_response("画面に何が映ってる？", **kwargs):
        pass


async def test_stream_response_with_images_payload() -> None:
    """images=[b64] → messages[1]["images"] is the same list, system has none."""
    _FakeSession.last_payload = None
    client = OllamaClient(model="qwen3.5:4b")
    fake_b64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    with patch("aituber.brain.local_llm.aiohttp.ClientSession", _FakeSession):
        await _drain(client, images=[fake_b64])

    assert _FakeSession.last_payload is not None
    msgs = _FakeSession.last_payload["messages"]
    assert len(msgs) == 2
    # system stays clean
    assert msgs[0]["role"] == "system"
    assert "images" not in msgs[0]
    # user carries the images list as-is
    assert msgs[1]["role"] == "user"
    assert msgs[1]["content"] == "画面に何が映ってる？"
    assert msgs[1]["images"] == [fake_b64]
    # streaming still on
    assert _FakeSession.last_payload["stream"] is True


async def test_stream_response_no_images_backward_compat() -> None:
    """images=None → no "images" key anywhere (matches text-only shape)."""
    _FakeSession.last_payload = None
    client = OllamaClient(model="qwen3.5:4b")
    with patch("aituber.brain.local_llm.aiohttp.ClientSession", _FakeSession):
        await _drain(client)

    assert _FakeSession.last_payload is not None
    msgs = _FakeSession.last_payload["messages"]
    assert "images" not in msgs[0]
    assert "images" not in msgs[1]


async def test_stream_response_empty_images_treated_as_text_only() -> None:
    """images=[] (empty list) → no "images" key, same as None."""
    _FakeSession.last_payload = None
    client = OllamaClient(model="qwen3.5:4b")
    with patch("aituber.brain.local_llm.aiohttp.ClientSession", _FakeSession):
        await _drain(client, images=[])

    assert _FakeSession.last_payload is not None
    assert "images" not in _FakeSession.last_payload["messages"][1]
