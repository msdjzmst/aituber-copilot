import pytest

from aituber.memory.db import MemoryDB
from aituber.memory.events_repo import EventsRepo
from aituber.memory.viewers_repo import ViewersRepo


@pytest.mark.asyncio
async def test_total_streams_seen_increments_across_streams(tmp_path):
    db = MemoryDB(tmp_path / "viewers.sqlite")
    conn = await db.connect()
    await db.init_schema()
    events = EventsRepo(conn)
    await events.ensure_stream("s1")
    await events.ensure_stream("s2")
    repo = ViewersRepo(conn)

    await repo.upsert_commenter(stream_id="s1", viewer_id="v1", display_name="太郎")
    cur = await conn.execute(
        "SELECT total_streams_seen, total_comments FROM viewer_profiles WHERE viewer_id=?",
        ("v1",),
    )
    row = await cur.fetchone()
    assert int(row["total_streams_seen"]) == 1
    assert int(row["total_comments"]) == 1

    await repo.upsert_commenter(stream_id="s2", viewer_id="v1", display_name="太郎")
    cur = await conn.execute(
        "SELECT total_streams_seen, total_comments FROM viewer_profiles WHERE viewer_id=?",
        ("v1",),
    )
    row = await cur.fetchone()
    assert int(row["total_streams_seen"]) == 2
    assert int(row["total_comments"]) == 2

    await repo.upsert_commenter(stream_id="s2", viewer_id="v1", display_name="太郎")
    cur = await conn.execute(
        "SELECT total_streams_seen, total_comments FROM viewer_profiles WHERE viewer_id=?",
        ("v1",),
    )
    row = await cur.fetchone()
    assert int(row["total_streams_seen"]) == 2
    assert int(row["total_comments"]) == 3

    await db.close()
