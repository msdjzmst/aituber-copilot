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


@pytest.mark.asyncio
async def test_running_gag_stream_use_count_resets_on_new_stream(tmp_path):
    db = MemoryDB(tmp_path / "gags.sqlite")
    conn = await db.connect()
    await db.init_schema()
    events = EventsRepo(conn)
    await events.ensure_stream("s1")
    await events.ensure_stream("s2")
    repo = RunningGagsRepo(conn)
    gag_id = await repo.create(
        stream_id="s1",
        phrase="右は罠",
        origin_context="右に行って落下",
        callback_line="さっきの右は罠が少しよぎりますね。",
        triggers=["右"],
        cooldown_seconds=0,
        max_uses_per_stream=1,
    )
    now = datetime.now(timezone.utc)
    assert await repo.candidates(stream_id="s1", query_text="また右行く？", at=now)
    await repo.mark_used(gag_id, stream_id="s1", at=now)
    assert await repo.candidates(stream_id="s1", query_text="また右行く？", at=now) == []

    # Exhausted on s1 must not block reuse on a later stream.
    c_s2 = await repo.candidates(stream_id="s2", query_text="また右行く？", at=now)
    assert len(c_s2) == 1
    assert c_s2[0].use_count_stream == 0
    await repo.mark_used(gag_id, stream_id="s2", at=now)
    assert await repo.candidates(stream_id="s2", query_text="また右行く？", at=now) == []
    await db.close()
