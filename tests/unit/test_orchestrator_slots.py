from __future__ import annotations

import asyncio
import random

import pytest
from forkcast.orchestrator.slots import NoCapacity, OverlapMeter, SlotPool


@pytest.mark.parametrize("capacity", [1, 2, 5])
async def test_the_limit_holds_under_contention(capacity: int) -> None:
    pool = SlotPool(capacity)
    live = highest = 0
    order = random.Random(7)  # noqa: S311

    async def use() -> None:
        nonlocal live, highest
        await pool.acquire()
        live += 1
        highest = max(highest, live)
        for _ in range(order.randrange(4)):
            await asyncio.sleep(0)
        live -= 1
        await pool.release()

    tasks = [asyncio.create_task(use()) for _ in range(60)]
    for task in tasks[::7]:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert highest == pool.peak == capacity


async def test_waiting_ends_when_no_slot_can_ever_return() -> None:
    pool = SlotPool(2)
    await pool.acquire(for_good=True)
    await pool.acquire()
    waiting = asyncio.create_task(pool.acquire())
    await asyncio.sleep(0)
    await pool.forfeit()
    with pytest.raises(NoCapacity):
        await asyncio.wait_for(waiting, 1)


def test_overlap_meter() -> None:
    meter = OverlapMeter()
    with meter.working():
        pass
    assert meter.report() == {"peak_parallel_workers": 1, "overlap_seconds": 0.0}
    with meter.working(), meter.working(), meter.working():
        pass
    assert meter.peak == 3
