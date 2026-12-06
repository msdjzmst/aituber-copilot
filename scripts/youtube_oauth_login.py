#!/usr/bin/env python3
"""Interactive YouTube OAuth login for private / members-only live chat.

Usage:
  pip install -e '.[youtube]'
  python scripts/youtube_oauth_login.py \\
    --client-secrets ./data/client_secret.json \\
    --token ./data/youtube_oauth.json

Then set in settings.yaml:
  youtube:
    auth_mode: oauth
    oauth_token_path: ./data/youtube_oauth.json
"""

from __future__ import annotations

import argparse
from pathlib import Path

from aituber.comments.youtube_auth import run_installed_app_login


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Google Cloud OAuth client secrets JSON (Desktop app)",
    )
    parser.add_argument(
        "--token",
        default="./data/youtube_oauth.json",
        help="Where to write the refreshable token JSON",
    )
    args = parser.parse_args()
    out = run_installed_app_login(
        client_secrets_path=args.client_secrets,
        token_path=args.token,
    )
    print(f"Wrote OAuth token to {Path(out).resolve()}")
    print("Set youtube.auth_mode: oauth and youtube.oauth_token_path to that file.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
