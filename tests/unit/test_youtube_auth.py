from __future__ import annotations

from aituber.comments.youtube_auth import YouTubeAuth


def test_api_key_goes_in_query_params() -> None:
    auth = YouTubeAuth(api_key="KEY")
    params = auth.request_params({"part": "snippet"})
    assert params["key"] == "KEY"
    assert auth.request_headers() == {}


def test_oauth_uses_bearer_and_strips_key() -> None:
    auth = YouTubeAuth(access_token="tok", api_key="should-not-leak")
    params = auth.request_params({"part": "snippet", "key": "should-not-leak"})
    assert "key" not in params
    assert auth.request_headers() == {"Authorization": "Bearer tok"}
