from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import sqlite_async


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class RunningGag:
    id: int
    phrase: str
    callback_line: str
    cooldown_seconds: int
    use_count_stream: int
    max_uses_per_stream: int


class RunningGagsRepo:
    def __init__(self, conn: sqlite_async.Connection) -> None:
        self.conn = conn

    async def create(
        self,
        *,
        stream_id: str,
        phrase: str,
        origin_context: str,
        callback_line: str,
        triggers: list[str] | None = None,
        approved_by_host: bool = True,
        cooldown_seconds: int = 600,
        max_uses_per_stream: int = 3,
    ) -> int:
        cur = await self.conn.execute(
            """
            INSERT INTO running_gags(stream_id, phrase, origin_stream_id, origin_context, triggers_json,
              safe_callback_lines_json, cooldown_seconds, max_uses_per_stream, status, approved_by_host,
              safe_to_reuse, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, 1, ?)
            """,
            (
                stream_id,
                phrase,
                stream_id,
                origin_context,
                json.dumps(triggers or [], ensure_ascii=False),
                json.dumps([callback_line], ensure_ascii=False),
                cooldown_seconds,
                max_uses_per_stream,
                1 if approved_by_host else 0,
                now_iso(),
            ),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def candidates(self, *, stream_id: str, query_text: str, at: datetime | None = None, limit: int = 3) -> list[RunningGag]:
        at = at or datetime.now(timezone.utc)
        cur = await self.conn.execute(
            """
            SELECT * FROM running_gags
            WHERE status='active' AND approved_by_host=1 AND safe_to_reuse=1
            ORDER BY created_at DESC
            LIMIT 50
            """
        )
        rows = await cur.fetchall()
        out: list[RunningGag] = []
        for row in rows:
            use_count_stream = int(row["use_count_stream"])
            # Per-stream budget: a prior stream's exhaustion must not block this one.
            if row["last_used_stream_id"] != stream_id:
                use_count_stream = 0
            if use_count_stream >= int(row["max_uses_per_stream"]):
                continue
            if row["last_used_at"]:
                last = datetime.fromisoformat(row["last_used_at"])
                if at - last < timedelta(seconds=int(row["cooldown_seconds"])):
                    continue
            triggers = json.loads(row["triggers_json"] or "[]")
            if triggers and not any(str(t) in query_text for t in triggers):
                continue
            lines = json.loads(row["safe_callback_lines_json"] or "[]")
            callback = lines[0] if lines else row["phrase"]
            out.append(
                RunningGag(
                    int(row["id"]),
                    row["phrase"],
                    callback,
                    int(row["cooldown_seconds"]),
                    use_count_stream,
                    int(row["max_uses_per_stream"]),
                )
            )
            if len(out) >= limit:
                break
        return out

    async def mark_used(self, gag_id: int, *, stream_id: str, at: datetime | None = None) -> None:
        at = at or datetime.now(timezone.utc)
        cur = await self.conn.execute(
            "SELECT last_used_stream_id, use_count_stream FROM running_gags WHERE id=?",
            (gag_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return
        if row["last_used_stream_id"] == stream_id:
            next_stream_count = int(row["use_count_stream"]) + 1
        else:
            next_stream_count = 1
        await self.conn.execute(
            """
            UPDATE running_gags SET use_count_stream=?, use_count_total=use_count_total+1,
              last_used_stream_id=?, last_used_at=? WHERE id=?
            """,
            (next_stream_count, stream_id, at.isoformat(), gag_id),
        )
        await self.conn.commit()

    async def block(self, gag_id: int) -> None:
        await self.conn.execute("UPDATE running_gags SET status='banned', safe_to_reuse=0 WHERE id=?", (gag_id,))
        await self.conn.commit()
