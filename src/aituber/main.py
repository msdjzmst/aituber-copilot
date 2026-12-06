from __future__ import annotations

import argparse
import asyncio

from aituber.core.config import AppConfig, ConfigNotFoundError, load_app_config
from aituber.core.logging import setup_logging
from aituber.memory.db import MemoryDB


async def init_db(config: AppConfig) -> None:
    db_path = config.get("memory", "db_path", default="./data/aituber.sqlite")
    db = MemoryDB(db_path)
    await db.connect()
    await db.init_schema()
    await db.close()
    print(f"initialized db: {db_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="AItuber Copilot MVP")
    parser.add_argument("--config", default=None)
    parser.add_argument("--init-db", action="store_true")
    args = parser.parse_args()
    setup_logging("INFO")
    try:
        config = load_app_config(args.config)
    except ConfigNotFoundError as exc:
        raise SystemExit(str(exc)) from exc
    if args.init_db:
        asyncio.run(init_db(config))
    else:
        print("AItuber Copilot scaffold. Run with --init-db or read README.md for Phase steps.")


if __name__ == "__main__":
    main()
