"""Unit tests for XAIClient (Grok over xAI's Responses API).

No network: aiohttp.ClientSession is replaced with a fake that records the
request and replays a canned SSE stream.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from aituber.brain.xai_llm import XAIClient

SSE = [
    b'event: response.created\n',
    b'data: {"type":"response.created","response":{"id":"r1","status":"in_progress"}}\n',
    b"\n",
    b'event: response.output_text.delta\n',
    b'data: {"type":"response.output_text.delta","delta":"\xe3\x81\x93\xe3\x82\x93"}\n',
    b"\n",
    b'event: response.output_text.delta\n',
    b'data: {"type":"response.output_text.delta","delta":"\xe3\x81\xab\xe3\x81\xa1\xe3\x81\xaf"}\n',
    b"\n",
    b'event: response.completed\n',
    b'data: {"type":"response.completed","response":{"id":"r1","status":"completed"}}\n',
    b"\n",
    b'event: response.output_text.delta\n',
    b'data: {"type":"response.output_text.delta","delta":"after completed"}\n',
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


async def test_streams_output_text_deltas_and_stops_at_completed() -> None:
    client = XAIClient(api_key="test-key")
    assert await _collect(client) == ["こん", "にちは"]


async def test_request_shape_text_only() -> None:
    client = XAIClient(api_key="test-key", model="grok-test", temperature=0.5)
    await _collect(client, system="短く")
    sent = _FakeSession.last
    assert sent["url"] == "https://api.x.ai/v1/responses"
    assert sent["headers"]["Authorization"] == "Bearer test-key"
    assert sent["json"]["model"] == "grok-test"
    assert sent["json"]["stream"] is True
    assert sent["json"]["temperature"] == 0.5
    assert sent["json"]["store"] is False
    assert sent["json"]["input"] == [
        {"role": "system", "content": "短く"},
        {"role": "user", "content": "やあ"},
    ]


async def test_images_become_input_image_data_urls() -> None:
    client = XAIClient(api_key="test-key")
    await _collect(client, images=["QUJD"])
    user = _FakeSession.last["json"]["input"][1]
    assert user["content"] == [
        {"type": "input_text", "text": "やあ"},
        {"type": "input_image", "image_url": "data:image/jpeg;base64,QUJD"},
    ]


def test_missing_key_fails_early(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="XAI_API_KEY"):
        XAIClient()
