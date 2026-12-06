from __future__ import annotations

from aituber.memory.running_gags_repo import RunningGagsRepo


async def save_bit(repo: RunningGagsRepo, *, stream_id: str, phrase: str, context: str, callback_line: str, triggers: list[str]) -> int:
    return await repo.create(
        stream_id=stream_id,
        phrase=phrase,
        origin_context=context,
        callback_line=callback_line,
        triggers=triggers,
        approved_by_host=True,
    )
