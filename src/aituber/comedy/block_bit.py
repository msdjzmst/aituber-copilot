from __future__ import annotations

from aituber.memory.running_gags_repo import RunningGagsRepo


async def block_bit(repo: RunningGagsRepo, gag_id: int) -> None:
    await repo.block(gag_id)
