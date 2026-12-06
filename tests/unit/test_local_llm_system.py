"""Unit tests for OllamaClient.stream_response system-prompt override.

Patches aiohttp.ClientSession so we can inspect the JSON payload posted to
Ollama without needing a running engine. Verifies that ``system=None``
preserves the historical default string (backward compat) and that a custom
``system`` overrides it.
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
            yield b'{"message": {"content": "x"}, "done": true}\n'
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
    async for _ in client.stream_response("hello", **kwargs):
        pass


async def test_default_system_prompt_preserved_when_none() -> None:
    _FakeSession.last_payload = None
    client = OllamaClient(model="qwen3.5:4b")
    with patch("aituber.brain.local_llm.aiohttp.ClientSession", _FakeSession):
        await _drain(client)

    assert _FakeSession.last_payload is not None
    msgs = _FakeSession.last_payload["messages"]
    assert msgs[0] == {"role": "system", "content": "日本語で短く答えてください。"}


async def test_custom_system_prompt_overrides_default() -> None:
    _FakeSession.last_payload = None
    client = OllamaClient(model="qwen3.5:4b")
    with patch("aituber.brain.local_llm.aiohttp.ClientSession", _FakeSession):
        await _drain(client, system="custom system prompt")

    assert _FakeSession.last_payload is not None
    msgs = _FakeSession.last_payload["messages"]
    assert msgs[0] == {"role": "system", "content": "custom system prompt"}
