from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator

import aiohttp

from aituber.comments.youtube_auth import YouTubeAuth


log = logging.getLogger(__name__)

PAID_OR_MEMBER_TYPES = frozenset(
    {
        "superChatEvent",
        "superStickerEvent",
        "newSponsorEvent",
        "memberMilestoneChatEvent",
        "membershipGiftingEvent",
        "giftMembershipReceivedEvent",
    }
)


@dataclass(slots=True)
class LiveComment:
    message_id: str
    author_channel_id: str
    author_display_name: str
    display_message: str
    published_at: datetime
    message_type: str = "textMessageEvent"
    is_owner: bool = False
    is_moderator: bool = False
    is_sponsor: bool = False
    amount_micros: int | None = None
    currency: str | None = None
    amount_display: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_paid_or_member_event(self) -> bool:
        return self.message_type in PAID_OR_MEMBER_TYPES


class LiveChatEnded(Exception):
    """live_chat が offline / 410 Gone でストリーム終了したことを示す。"""


class QuotaExceeded(Exception):
    """YouTube API quota 枯渇。 demo 全体は継続するが comment_worker は exit。"""


_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_LIVE_CHAT_MESSAGES_URL = "https://www.googleapis.com/youtube/v3/liveChat/messages"


def credential_from_env(yaml_value: str, env_name: str) -> str:
    """Return the environment value when it is non-empty, otherwise the YAML value."""
    env_value = os.environ.get(env_name)
    if env_value:
        return env_value
    return yaml_value


def _http_error(status: int, reason: str) -> RuntimeError:
    """Status and reason only. The request URL carries the API key in the query."""
    text = f"YouTube HTTP {status} {reason}".rstrip()
    return RuntimeError(text)


async def resolve_live_chat_id_from_video(
    api_key: str | None = None,
    video_id: str = "",
    *,
    auth: YouTubeAuth | None = None,
    session: aiohttp.ClientSession | None = None,
) -> str | None:
    """videos.list で liveStreamingDetails.activeLiveChatId を引く。

    activeLiveChatId が null / video が live でない / 配信前 / 配信終了済 → None。
    HTTP error は raise (caller の retry loop で処理する想定)。
    """
    youtube_auth = auth or YouTubeAuth(api_key=api_key)
    params = youtube_auth.request_params({"part": "liveStreamingDetails", "id": video_id})
    headers = youtube_auth.request_headers()
    own = session is None
    s = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
    try:
        async with s.get(_VIDEOS_URL, params=params, headers=headers) as resp:
            if resp.status >= 400:
                raise _http_error(resp.status, str(getattr(resp, "reason", "") or ""))
            data = await resp.json()
        items = data.get("items", [])
        if not items:
            return None
        details = items[0].get("liveStreamingDetails", {})
        return details.get("activeLiveChatId")
    finally:
        if own:
            await s.close()


class YouTubeLiveChatStream:
    """Production implementation of liveChatMessages.list polling.

    Polls indefinitely, yielding LiveComment objects. Raises LiveChatEnded /
    QuotaExceeded for fatal stop conditions. Network errors and 5xx are retried
    with WARN log; 4xx is retried up to 5 times before fatal stop.

    Pass ``auth=YouTubeAuth(access_token=...)`` for private / members-only chat
    that cannot be read with a public API key.
    """

    def __init__(
        self,
        *,
        live_chat_id: str,
        api_key: str | None = None,
        auth: YouTubeAuth | None = None,
        max_results: int = 200,
        poll_interval_min_sec: float = 5.0,
    ) -> None:
        self.auth = auth or YouTubeAuth(api_key=api_key)
        self.api_key = self.auth.api_key or ""
        self.live_chat_id = live_chat_id
        self.max_results = max_results
        self.poll_interval_min_sec = poll_interval_min_sec
        self._next_page_token: str | None = None

    async def comments(self) -> AsyncIterator[LiveComment]:
        consecutive_4xx = 0
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            while True:
                params = self.auth.request_params(
                    {
                        "liveChatId": self.live_chat_id,
                        "part": "snippet,authorDetails",
                        "maxResults": self.max_results,
                    }
                )
                headers = self.auth.request_headers()
                if self._next_page_token is not None:
                    params["pageToken"] = self._next_page_token
                try:
                    async with session.get(
                        _LIVE_CHAT_MESSAGES_URL, params=params, headers=headers
                    ) as resp:
                        status = resp.status
                        if status == 410:
                            raise LiveChatEnded("live chat ended (410 Gone)")
                        if status == 403:
                            data = await _safe_json(resp)
                            reason = _first_error_reason(data)
                            if reason == "quotaExceeded":
                                raise QuotaExceeded(reason)
                        if 400 <= status < 500:
                            consecutive_4xx += 1
                            log.warning(
                                "[YOUTUBE] poll 4xx (%d/5): status=%d", consecutive_4xx, status
                            )
                            if consecutive_4xx >= 5:
                                raise RuntimeError(
                                    f"5 consecutive 4xx errors, last status={status}"
                                )
                            await asyncio.sleep(self.poll_interval_min_sec)
                            continue
                        if status >= 500:
                            log.warning("[YOUTUBE] poll 5xx: status=%d, retrying", status)
                            await asyncio.sleep(self.poll_interval_min_sec)
                            continue
                        if status >= 300:
                            log.warning(
                                "[YOUTUBE] poll unexpected status=%d reason=%s, retrying",
                                status,
                                str(getattr(resp, "reason", "") or ""),
                            )
                            await asyncio.sleep(self.poll_interval_min_sec)
                            continue
                        data = await resp.json()
                except (LiveChatEnded, QuotaExceeded):
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    log.warning(
                        "[YOUTUBE] poll network error: %s, retrying in %.1fs",
                        type(exc).__name__,
                        self.poll_interval_min_sec,
                    )
                    await asyncio.sleep(self.poll_interval_min_sec)
                    continue

                consecutive_4xx = 0
                # 0 件レスポンスでも nextPageToken は引き継ぐ (= 同じコメ重複防止)
                self._next_page_token = data.get("nextPageToken") or self._next_page_token
                polling_ms = int(data.get("pollingIntervalMillis", 5000))
                sleep_sec = max(polling_ms / 1000.0, self.poll_interval_min_sec)
                for item in data.get("items", []):
                    yield _parse_live_comment(item)
                await asyncio.sleep(sleep_sec)


async def _safe_json(resp: aiohttp.ClientResponse) -> dict[str, Any]:
    try:
        return await resp.json()
    except Exception:
        return {}


def _first_error_reason(data: dict[str, Any]) -> str:
    errs = data.get("error", {}).get("errors", []) if isinstance(data, dict) else []
    if errs and isinstance(errs[0], dict):
        return str(errs[0].get("reason", ""))
    return ""


def _parse_money_fields(snippet: dict[str, Any]) -> tuple[int | None, str | None, str | None]:
    details = snippet.get("superChatDetails") or snippet.get("superStickerDetails") or {}
    if not isinstance(details, dict) or not details:
        return None, None, None
    amount_raw = details.get("amountMicros")
    amount_micros = int(amount_raw) if amount_raw is not None else None
    currency = details.get("currency")
    amount_display = details.get("amountDisplayString")
    return (
        amount_micros,
        str(currency) if currency else None,
        str(amount_display) if amount_display else None,
    )


def _parse_live_comment(item: dict[str, Any]) -> LiveComment:
    snippet = item.get("snippet", {}) or {}
    author = item.get("authorDetails", {}) or {}
    amount_micros, currency, amount_display = _parse_money_fields(snippet)
    return LiveComment(
        message_id=str(item.get("id", "")),
        author_channel_id=str(author.get("channelId", "")),
        author_display_name=str(author.get("displayName", "")),
        display_message=str(snippet.get("displayMessage", "")),
        published_at=_parse_published_at(snippet.get("publishedAt", "")),
        message_type=str(snippet.get("type", "textMessageEvent")),
        is_owner=bool(author.get("isChatOwner", False)),
        is_moderator=bool(author.get("isChatModerator", False)),
        is_sponsor=bool(author.get("isChatSponsor", False)),
        amount_micros=amount_micros,
        currency=currency,
        amount_display=amount_display,
        raw=item,
    )


def _parse_published_at(s: str) -> datetime:
    if not s:
        return datetime.fromtimestamp(0)
    try:
        # YouTube API returns "2024-01-15T12:34:56.789Z"
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0)
