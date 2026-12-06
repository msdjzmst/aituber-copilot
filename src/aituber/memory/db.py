from __future__ import annotations

from pathlib import Path

from . import sqlite_async


class MemoryDB:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.conn: sqlite_async.Connection | None = None

    async def connect(self) -> sqlite_async.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = await sqlite_async.connect(self.path)
        self.conn.row_factory = sqlite_async.Row
        await self.conn.execute("PRAGMA foreign_keys=ON")
        await self.conn.execute("PRAGMA journal_mode=WAL")
        return self.conn

    async def init_schema(self) -> None:
        if self.conn is None:
            await self.connect()
        assert self.conn is not None
        schema_path = Path(__file__).with_name("schema.sql")
        await self.conn.executescript(schema_path.read_text(encoding="utf-8"))
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn is not None:
            await self.conn.close()
            self.conn = None
