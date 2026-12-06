#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio

from aituber.vtube.vts_client import VTSConfig, VTubeStudioClient


async def main_async() -> None:
    parser = argparse.ArgumentParser(description="Probe VTube Studio Public API.")
    parser.add_argument("--url", default="ws://localhost:8001")
    parser.add_argument("--plugin-name", default="AItuber Controller")
    parser.add_argument("--developer", default="local")
    parser.add_argument("--token-path", default="./data/vtube_studio_token.txt")
    parser.add_argument("--list-hotkeys", action="store_true")
    parser.add_argument("--trigger-hotkey", default=None)
    parser.add_argument("--mouth", type=float, default=None)
    args = parser.parse_args()

    client = VTubeStudioClient(VTSConfig(args.url, args.plugin_name, args.developer, args.token_path))
    await client.connect()
    try:
        if args.list_hotkeys:
            hotkeys = await client.list_hotkeys()
            for hk in hotkeys:
                print(f"{hk.get('name')}\t{hk.get('hotkeyID')}")
        if args.trigger_hotkey:
            print(await client.trigger_hotkey(args.trigger_hotkey))
        if args.mouth is not None:
            await client.set_mouth_open(args.mouth)
            print(f"set mouth open: {args.mouth}")
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main_async())
