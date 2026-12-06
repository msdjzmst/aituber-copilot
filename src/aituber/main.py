from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from aituber.core.config import AppConfig
from aituber.core.logging import setup_logging
from aituber.memory.db import MemoryDB


async def init_db(config_path: str) -> None:
    config = AppConfig.load(config_path)
    db_path = config.get("memory", "db_path", default="./data/aituber.sqlite")
    db = MemoryDB(db_path)
    await db.connect()
    await db.init_schema()
    await db.close()
    print(f"initialized db: {db_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AItuber Copilot MVP")
    parser.add_argument("--config", default="config/settings.example.yaml")
    parser.add_argument("--init-db", action="store_true")
    args = parser.parse_args()
    setup_logging("INFO")
    if args.init_db:
        asyncio.run(init_db(args.config))
    else:
        print("AItuber Copilot scaffold. Run with --init-db or read README.md for Phase steps.")


if __name__ == "__main__":
    main()
