from __future__ import annotations

import json
from datetime import datetime, timezone

from . import sqlite_async


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryCardsRepo:
    def __init__(self, conn: sqlite_async.Connection) -> None:
        self.conn = conn

    async def create(
        self,
        *,
        stream_id: str,
        type: str,
        title: str,
        summary: str,
        callback_line: str | None = None,
        people: list[str] | None = None,
        keywords: list[str] | None = None,
        salience: float = 0.5,
        safe_to_reuse: bool = True,
    ) -> int:
        cur = await self.conn.execute(
            """
            INSERT INTO memory_cards(stream_id, type, title, summary, people_json, keywords_json, callback_line,
             safe_to_reuse, salience, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stream_id,
                type,
                title,
                summary,
                json.dumps(people or [], ensure_ascii=False),
                json.dumps(keywords or [], ensure_ascii=False),
                callback_line,
                1 if safe_to_reuse else 0,
                salience,
                now_iso(),
            ),
        )
        await self.conn.commit()
        return int(cur.lastrowid)
