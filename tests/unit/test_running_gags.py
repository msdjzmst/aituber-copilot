from datetime import datetime, timedelta, timezone

import pytest

from aituber.memory.db import MemoryDB
from aituber.memory.events_repo import EventsRepo
from aituber.memory.running_gags_repo import RunningGagsRepo


@pytest.mark.asyncio
async def test_running_gag_cooldown(tmp_path):
    db = MemoryDB(tmp_path / "test.sqlite")
    conn = await db.connect()
    await db.init_schema()
    events = EventsRepo(conn)
    await events.ensure_stream("s1")
    repo = RunningGagsRepo(conn)
    gag_id = await repo.create(stream_id="s1", phrase="右は罠", origin_context="右に行って落下", callback_line="さっきの右は罠が少しよぎりますね。", triggers=["右"], cooldown_seconds=600)
    now = datetime.now(timezone.utc)
    c1 = await repo.candidates(stream_id="s1", query_text="また右行く？", at=now)
    assert len(c1) == 1
    await repo.mark_used(gag_id, stream_id="s1", at=now)
    c2 = await repo.candidates(stream_id="s1", query_text="また右行く？", at=now + timedelta(minutes=5))
    assert c2 == []
    c3 = await repo.candidates(stream_id="s1", query_text="また右行く？", at=now + timedelta(minutes=11))
    assert len(c3) == 1
    await db.close()
