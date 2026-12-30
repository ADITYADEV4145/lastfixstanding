from __future__ import annotations

import asyncio

import pytest
from forkcast.evaluation.quiet import Quiet


async def test_a_timed_trial_never_shares_the_evaluator() -> None:
    quiet = Quiet()
    running: list[bool] = []
    shared = 0

    async def trial(timed: bool, delay: float) -> None:
        nonlocal shared
        await asyncio.sleep(delay)
        async with quiet.trial(timed=timed):
            running.append(timed)
            assert running == [True] or not any(running)
            shared = max(shared, len(running))
            await asyncio.sleep(0.002)
            assert running == [True] or not any(running)
            running.remove(timed)

    async with asyncio.timeout(5):
        await asyncio.gather(*(trial(n % 4 == 0, n % 5 / 1_000) for n in range(40)))
    assert shared > 1, "the others still run side by side"


async def test_a_cancelled_trial_makes_way() -> None:
    quiet = Quiet()

    async def hold(timed: bool) -> None:
        async with quiet.trial(timed=timed):
            await asyncio.Event().wait()

    plain = asyncio.create_task(hold(False))
    await asyncio.sleep(0)
    waiting = asyncio.create_task(hold(True))
    await asyncio.sleep(0.01)
    for task in (waiting, plain):
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    async with asyncio.timeout(1):
        async with quiet.trial(timed=True):
            pass
        async with quiet.trial(timed=False):
            pass
