"""Unit tests for YouTubeLiveChatStream + resolve_live_chat_id_from_video.

Patches aiohttp.ClientSession in the youtube_stream module so we never hit
the real YouTube API. Verifies:
- resolve returns liveChatId on success
- resolve returns None when activeLiveChatId is null / no items
- comments() polling: yields parsed LiveComment, updates nextPageToken
- comments() raises LiveChatEnded on 410 Gone
- comments() raises QuotaExceeded on 403 reason=quotaExceeded
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from aituber.comments.youtube_stream import (
    LiveChatEnded,
    QuotaExceeded,
    YouTubeLiveChatStream,
    resolve_live_chat_id_from_video,
)


class _FakeResp:
    def __init__(self, status: int = 200, json_data: dict[str, Any] | None = None) -> None:
        self.status = status
        self._json_data = json_data or {}

    async def __aenter__(self) -> "_FakeResp":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise aiohttp.ClientResponseError(
                request_info=None,  # type: ignore[arg-type]
                history=(),
                status=self.status,
                message=str(self.status),
            )

    async def json(self) -> dict[str, Any]:
        return self._json_data


class _FakeSession:
    response_queue: list[_FakeResp] = []
    last_get_args: tuple[str, dict[str, Any]] | None = None

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def close(self) -> None:
        return None

    def get(self, url: str, *, params: dict[str, Any] | None = None, **kwargs: Any) -> _FakeResp:
        type(self).last_get_args = (url, dict(params or {}))
        if not type(self).response_queue:
            raise RuntimeError("response queue exhausted in test")
        return type(self).response_queue.pop(0)


def _setup(*responses: _FakeResp) -> None:
    _FakeSession.response_queue = list(responses)
    _FakeSession.last_get_args = None


async def test_resolve_returns_live_chat_id() -> None:
    _setup(
        _FakeResp(
            200,
            {"items": [{"liveStreamingDetails": {"activeLiveChatId": "KicKGFVDxxx"}}]},
        )
    )
    with patch("aituber.comments.youtube_stream.aiohttp.ClientSession", _FakeSession):
        result = await resolve_live_chat_id_from_video("API_KEY", "VIDEO_ID")
    assert result == "KicKGFVDxxx"
    assert _FakeSession.last_get_args is not None
    url, params = _FakeSession.last_get_args
    assert "videos" in url
    assert params["id"] == "VIDEO_ID"
    assert params["key"] == "API_KEY"


async def test_resolve_returns_none_when_no_active_chat() -> None:
    """activeLiveChatId が null (= 配信前 / 配信終了) の場合は None を返す。"""
    _setup(
        _FakeResp(
            200,
            {"items": [{"liveStreamingDetails": {"actualStartTime": "2024-01-01T00:00:00Z"}}]},
        )
    )
    with patch("aituber.comments.youtube_stream.aiohttp.ClientSession", _FakeSession):
        result = await resolve_live_chat_id_from_video("API_KEY", "VIDEO_ID")
    assert result is None


async def test_comments_yields_parsed_and_updates_next_page_token() -> None:
    """1 ページ取得 → LiveComment を yield、 nextPageToken をインスタンスに保存。"""
    _setup(
        _FakeResp(
            200,
            {
                "nextPageToken": "TOKEN1",
                "pollingIntervalMillis": 100,
                "items": [
                    {
                        "id": "MSG1",
                        "snippet": {
                            "displayMessage": "hello",
                            "publishedAt": "2024-01-15T12:34:56Z",
                            "type": "textMessageEvent",
                        },
                        "authorDetails": {
                            "channelId": "UC123",
                            "displayName": "alice",
                            "isChatOwner": False,
                            "isChatModerator": False,
                            "isChatSponsor": False,
                        },
                    }
                ],
            },
        )
    )
    stream = YouTubeLiveChatStream(api_key="K", live_chat_id="C", poll_interval_min_sec=0.01)
    with patch("aituber.comments.youtube_stream.aiohttp.ClientSession", _FakeSession):
        collected = []
        async for c in stream.comments():
            collected.append(c)
            break  # break to close the generator before next sleep

    assert len(collected) == 1
    assert collected[0].message_id == "MSG1"
    assert collected[0].display_message == "hello"
    assert collected[0].author_display_name == "alice"
    assert collected[0].author_channel_id == "UC123"
    assert stream._next_page_token == "TOKEN1"


async def test_comments_410_raises_live_chat_ended() -> None:
    _setup(_FakeResp(410, {}))
    stream = YouTubeLiveChatStream(api_key="K", live_chat_id="C", poll_interval_min_sec=0.01)
    with patch("aituber.comments.youtube_stream.aiohttp.ClientSession", _FakeSession):
        with pytest.raises(LiveChatEnded):
            async for _ in stream.comments():
                pass


async def test_comments_403_quota_raises_quota_exceeded() -> None:
    _setup(
        _FakeResp(
            403,
            {"error": {"errors": [{"reason": "quotaExceeded", "message": "quota"}]}},
        )
    )
    stream = YouTubeLiveChatStream(api_key="K", live_chat_id="C", poll_interval_min_sec=0.01)
    with patch("aituber.comments.youtube_stream.aiohttp.ClientSession", _FakeSession):
        with pytest.raises(QuotaExceeded):
            async for _ in stream.comments():
                pass
