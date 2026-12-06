from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from . import sqlite_async


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EventsRepo:
    def __init__(self, conn: sqlite_async.Connection) -> None:
        self.conn = conn

    async def ensure_stream(self, stream_id: str, *, title: str | None = None) -> None:
        now = now_iso()
        await self.conn.execute(
            """
            INSERT INTO streams(id, title, started_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at
            """,
            (stream_id, title, now, now, now),
        )
        await self.conn.commit()

    async def insert_event(
        self,
        *,
        stream_id: str,
        source: str,
        text: str | None = None,
        speaker_id: str | None = None,
        speaker_name: str | None = None,
        raw_payload: dict[str, Any] | None = None,
        importance: float = 0,
        timestamp: str | None = None,
    ) -> int:
        timestamp = timestamp or now_iso()
        raw = json.dumps(raw_payload or {}, ensure_ascii=False)
        cur = await self.conn.execute(
            """
            INSERT INTO events(stream_id, timestamp, source, speaker_id, speaker_name, text, raw_payload_json, importance, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (stream_id, timestamp, source, speaker_id, speaker_name, text, raw, importance, now_iso()),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def search_events(self, *, stream_id: str, query: str, limit: int = 5) -> list[sqlite_async.Row]:
        cur = await self.conn.execute(
            """
            SELECT e.* FROM events_fts f
            JOIN events e ON e.id = f.rowid
            WHERE events_fts MATCH ? AND e.stream_id = ?
            ORDER BY bm25(events_fts)
            LIMIT ?
            """,
            (query, stream_id, limit),
        )
        return await cur.fetchall()
