from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator


class Quiet:
    """Lets a timed trial run while no other trial of this evaluator does.

    Timelines may be measured side by side in separate sandboxes, but one process sends all the
    requests and runs the authoriser. Its load would show up in the response times.
    """

    def __init__(self) -> None:
        self._changed = asyncio.Condition()
        self._running = 0
        self._timed_waiting = 0
        self._timed_running = False

    @contextlib.asynccontextmanager
    async def trial(self, *, timed: bool) -> AsyncIterator[None]:
        async with self._changed:
            if timed:
                self._timed_waiting += 1
                try:
                    await self._changed.wait_for(lambda: not self._running)
                finally:
                    self._timed_waiting -= 1
                    self._changed.notify_all()
            else:
                await self._changed.wait_for(
                    lambda: not self._timed_running and not self._timed_waiting
                )
            self._running += 1
            self._timed_running = timed
        try:
            yield
        finally:
            await asyncio.shield(self._leave())

    async def _leave(self) -> None:
        async with self._changed:
            self._running -= 1
            self._timed_running = False
            self._changed.notify_all()
