"""Unit tests for XAIClient (Grok over xAI's chat completions API).

No network: aiohttp.ClientSession is replaced with a fake that records the
request and replays a canned SSE stream.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from aituber.brain.xai_llm import XAIClient

SSE = [
    b'data: {"choices":[{"index":0,"delta":{"role":"assistant","reasoning_content":"hm"}}]}\n',
    b"\n",
    b'data: {"choices":[{"index":0,"delta":{"content":"\xe3\x81\x93\xe3\x82\x93"}}]}\n',
    b"\n",
    b'data: {"choices":[{"index":0,"delta":{"content":"\xe3\x81\xab\xe3\x81\xa1\xe3\x81\xaf"}}]}\n',
    b"\n",
    b"data: [DONE]\n",
    b'data: {"choices":[{"index":0,"delta":{"content":"after done"}}]}\n',
]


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
            for line in SSE:
                yield line

        return _it()


class _FakeSession:
    last: dict[str, Any] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def post(self, url: str, *, json: dict[str, Any], headers: dict[str, str], **kw: Any) -> _FakeResp:
        type(self).last = {"url": url, "json": json, "headers": headers}
        return _FakeResp()


async def _collect(client: XAIClient, **kwargs: Any) -> list[str]:
    with patch("aituber.brain.xai_llm.aiohttp.ClientSession", _FakeSession):
        return [t async for t in client.stream_response("やあ", **kwargs)]


async def test_streams_content_deltas_and_stops_at_done() -> None:
    client = XAIClient(api_key="test-key")
    assert await _collect(client) == ["こん", "にちは"]


async def test_request_shape_text_only() -> None:
    client = XAIClient(api_key="test-key", model="grok-test", temperature=0.5)
    await _collect(client, system="短く")
    sent = _FakeSession.last
    assert sent["url"] == "https://api.x.ai/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer test-key"
    assert sent["json"]["model"] == "grok-test"
    assert sent["json"]["stream"] is True
    assert sent["json"]["temperature"] == 0.5
    assert sent["json"]["messages"] == [
        {"role": "system", "content": "短く"},
        {"role": "user", "content": "やあ"},
    ]


async def test_images_become_data_urls() -> None:
    client = XAIClient(api_key="test-key")
    await _collect(client, images=["QUJD"])
    user = _FakeSession.last["json"]["messages"][1]
    assert user["content"] == [
        {"type": "text", "text": "やあ"},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}},
    ]


def test_missing_key_fails_early(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="XAI_API_KEY"):
        XAIClient()
