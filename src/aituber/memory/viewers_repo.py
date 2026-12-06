from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from . import sqlite_async


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class GreetingDecision:
    greeting_type: str
    line: str


class ViewersRepo:
    def __init__(self, conn: sqlite_async.Connection, *, long_time_no_see_days: int = 30) -> None:
        self.conn = conn
        self.long_time_no_see_days = long_time_no_see_days

    async def upsert_commenter(self, *, stream_id: str, viewer_id: str, display_name: str, comment_at: str | None = None) -> GreetingDecision:
        comment_at = comment_at or now_iso()
        cur = await self.conn.execute("SELECT * FROM viewer_profiles WHERE viewer_id = ?", (viewer_id,))
        existing = await cur.fetchone()
        if existing is None:
            await self.conn.execute(
                """
                INSERT INTO viewer_profiles(viewer_id, current_display_name, display_name_history_json, first_seen_at, last_seen_at,
                  total_streams_seen, total_comments, relationship_level, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, 1, 'new', ?, ?)
                """,
                (viewer_id, display_name, json.dumps([display_name], ensure_ascii=False), comment_at, comment_at, now_iso(), now_iso()),
            )
            greeting_type = "first_time"
        else:
            hist = json.loads(existing["display_name_history_json"] or "[]")
            if display_name not in hist:
                hist.append(display_name)
            total_comments = int(existing["total_comments"]) + 1
            # Count prior streams for relationship level.
            stream_cur = await self.conn.execute(
                "SELECT COUNT(*) AS c FROM viewer_stream_attendance WHERE viewer_id = ? AND stream_id <> ?",
                (viewer_id, stream_id),
            )
            prior_streams = int((await stream_cur.fetchone())["c"])
            if prior_streams >= 4:
                relationship = "regular"
                greeting_type = "regular"
            elif prior_streams >= 1:
                relationship = "returning"
                greeting_type = "returning"
            else:
                relationship = "returning"
                greeting_type = "returning"
            await self.conn.execute(
                """
                UPDATE viewer_profiles SET current_display_name=?, display_name_history_json=?, last_seen_at=?,
                  total_comments=?, relationship_level=?, updated_at=? WHERE viewer_id=?
                """,
                (display_name, json.dumps(hist, ensure_ascii=False), comment_at, total_comments, relationship, now_iso(), viewer_id),
            )

        await self.conn.execute(
            """
            INSERT INTO viewer_stream_attendance(stream_id, viewer_id, first_comment_at, last_comment_at, comment_count, created_at)
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(stream_id, viewer_id) DO UPDATE SET
              last_comment_at=excluded.last_comment_at,
              comment_count=comment_count+1
            """,
            (stream_id, viewer_id, comment_at, comment_at, now_iso()),
        )
        # Keep the denormalized counter aligned with distinct attendance rows.
        streams_cur = await self.conn.execute(
            "SELECT COUNT(*) AS c FROM viewer_stream_attendance WHERE viewer_id = ?",
            (viewer_id,),
        )
        total_streams_seen = int((await streams_cur.fetchone())["c"])
        await self.conn.execute(
            "UPDATE viewer_profiles SET total_streams_seen=?, updated_at=? WHERE viewer_id=?",
            (total_streams_seen, now_iso(), viewer_id),
        )
        await self.conn.commit()
        return GreetingDecision(greeting_type=greeting_type, line=self._line(display_name, greeting_type))

    async def mark_greeted(self, *, stream_id: str, viewer_id: str) -> None:
        await self.conn.execute(
            "UPDATE viewer_stream_attendance SET greeted_this_stream=1 WHERE stream_id=? AND viewer_id=?",
            (stream_id, viewer_id),
        )
        await self.conn.execute("UPDATE viewer_profiles SET last_greeted_at=?, updated_at=? WHERE viewer_id=?", (now_iso(), now_iso(), viewer_id))
        await self.conn.commit()

    @staticmethod
    def _line(display_name: str, greeting_type: str) -> str:
        if greeting_type == "first_time":
            return f"{display_name}さん、こんばんは。来てくれてありがとうございます。"
        if greeting_type == "regular":
            return f"{display_name}さん、いつもありがとうございます。今日もよろしくお願いします。"
        if greeting_type == "long_time_no_see":
            return f"{display_name}さん、お久しぶりです。また来てくれてありがとうございます。"
        return f"{display_name}さん、今日もありがとうございます。"
