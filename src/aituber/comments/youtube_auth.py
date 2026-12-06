from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


YOUTUBE_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"


@dataclass(slots=True)
class YouTubeAuth:
    """Either a public API key or an OAuth bearer token for private live chat."""

    api_key: str | None = None
    access_token: str | None = None

    def request_params(self, params: dict[str, Any]) -> dict[str, Any]:
        out = dict(params)
        if self.access_token:
            out.pop("key", None)
            return out
        if self.api_key:
            out["key"] = self.api_key
        return out

    def request_headers(self) -> dict[str, str]:
        if self.access_token:
            return {"Authorization": f"Bearer {self.access_token}"}
        return {}


def load_oauth_access_token(
    *,
    token_path: str | Path,
    client_secrets_path: str | Path | None = None,
) -> str:
    """Load a stored OAuth token and refresh it when expired.

    Requires the optional ``youtube`` extra:
    ``pip install -e '.[youtube]'``.
    """
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise RuntimeError(
            "YouTube OAuth requires google-auth. Install with `pip install -e '.[youtube]'`"
        ) from exc

    path = Path(token_path)
    if not path.is_file():
        raise RuntimeError(
            f"OAuth token file not found: {path}. Run scripts/youtube_oauth_login.py first."
        )
    creds = Credentials.from_authorized_user_file(str(path), [YOUTUBE_READONLY_SCOPE])
    if creds.valid:
        return str(creds.token)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        path.write_text(creds.to_json(), encoding="utf-8")
        return str(creds.token)
    secrets = Path(client_secrets_path) if client_secrets_path else None
    if secrets is None or not secrets.is_file():
        raise RuntimeError(
            "OAuth token is invalid/expired and no refresh is possible. "
            "Re-run scripts/youtube_oauth_login.py with a client secrets file."
        )
    raise RuntimeError(
        "OAuth token needs an interactive login. Run scripts/youtube_oauth_login.py."
    )


def run_installed_app_login(
    *,
    client_secrets_path: str | Path,
    token_path: str | Path,
) -> Path:
    """Interactive browser login; writes a refreshable token JSON."""
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise RuntimeError(
            "YouTube OAuth login requires google-auth-oauthlib. "
            "Install with `pip install -e '.[youtube]'`"
        ) from exc

    secrets = Path(client_secrets_path)
    out = Path(token_path)
    if not secrets.is_file():
        raise FileNotFoundError(f"client secrets not found: {secrets}")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(secrets), [YOUTUBE_READONLY_SCOPE]
    )
    creds = flow.run_local_server(port=0)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(creds.to_json(), encoding="utf-8")
    return out
