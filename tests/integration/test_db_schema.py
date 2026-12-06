import pytest

from aituber.memory.db import MemoryDB
from aituber.memory.events_repo import EventsRepo
from aituber.memory.viewers_repo import ViewersRepo


@pytest.mark.asyncio
async def test_db_schema_and_viewer_returning(tmp_path):
    db = MemoryDB(tmp_path / "test.sqlite")
    conn = await db.connect()
    await db.init_schema()
    events = EventsRepo(conn)
    await events.ensure_stream("s_prev")
    await events.ensure_stream("s_now")
    viewers = ViewersRepo(conn)
    first = await viewers.upsert_commenter(stream_id="s_prev", viewer_id="abc", display_name="山田")
    assert first.greeting_type == "first_time"
    returning = await viewers.upsert_commenter(stream_id="s_now", viewer_id="abc", display_name="山田")
    assert returning.greeting_type in {"returning", "regular"}
    assert "今日も" in returning.line or "いつも" in returning.line
    await db.close()
