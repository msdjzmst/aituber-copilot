from __future__ import annotations

from dataclasses import dataclass

from . import sqlite_async

from .running_gags_repo import RunningGagsRepo


@dataclass(slots=True)
class ActiveMemory:
    source: str
    title: str
    summary: str
    callback_line: str | None
    score: float
    source_id: int | None = None


class MemoryRetriever:
    def __init__(self, conn: sqlite_async.Connection) -> None:
        self.conn = conn
        self.running_gags = RunningGagsRepo(conn)

    async def retrieve(
        self,
        *,
        stream_id: str,
        query_text: str,
        viewer_id: str | None = None,
        game_state: str | None = None,
        limit: int = 5,
    ) -> list[ActiveMemory]:
        q = " ".join(x for x in [query_text, game_state or ""] if x).strip()
        out: list[ActiveMemory] = []
        if q:
            try:
                cur = await self.conn.execute(
                    """
                    SELECT mc.*, bm25(memory_cards_fts) AS rank FROM memory_cards_fts f
                    JOIN memory_cards mc ON mc.id = f.rowid
                    WHERE memory_cards_fts MATCH ? AND mc.stream_id = ? AND mc.safe_to_reuse=1
                    ORDER BY rank LIMIT ?
                    """,
                    (q, stream_id, limit),
                )
                for row in await cur.fetchall():
                    out.append(ActiveMemory("memory_card", row["title"], row["summary"], row["callback_line"], float(row["salience"]), int(row["id"])))
            except Exception:
                # FTS query syntax can fail for arbitrary Japanese punctuation. Fall back to LIKE.
                cur = await self.conn.execute(
                    """
                    SELECT * FROM memory_cards WHERE stream_id=? AND safe_to_reuse=1
                    AND (title LIKE ? OR summary LIKE ? OR callback_line LIKE ?)
                    ORDER BY salience DESC LIMIT ?
                    """,
                    (stream_id, f"%{query_text}%", f"%{query_text}%", f"%{query_text}%", limit),
                )
                for row in await cur.fetchall():
                    out.append(ActiveMemory("memory_card", row["title"], row["summary"], row["callback_line"], float(row["salience"]), int(row["id"])))

        if len(out) < limit:
            for gag in await self.running_gags.candidates(stream_id=stream_id, query_text=q, limit=limit - len(out)):
                out.append(ActiveMemory("running_gag", gag.phrase, gag.callback_line, gag.callback_line, 0.9, gag.id))
        return out[:limit]
