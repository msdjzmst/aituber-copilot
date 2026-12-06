from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

Row = sqlite3.Row


class Cursor:
    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self._cursor = cursor
        self.lastrowid = cursor.lastrowid

    async def fetchone(self):
        return self._cursor.fetchone()

    async def fetchall(self):
        return self._cursor.fetchall()


class Connection:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._conn.row_factory = sqlite3.Row

    @property
    def row_factory(self):
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, value):
        self._conn.row_factory = value

    async def execute(self, sql: str, parameters: tuple[Any, ...] = ()) -> Cursor:
        cur = self._conn.execute(sql, parameters)
        return Cursor(cur)

    async def executescript(self, script: str) -> None:
        self._conn.executescript(script)

    async def commit(self) -> None:
        self._conn.commit()

    async def close(self) -> None:
        self._conn.close()


async def connect(path: str | Path) -> Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return Connection(conn)
