from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager


class NoCapacity(Exception):
    pass


class SlotPool:
    """Counts sandboxes that exist. A slot comes back only when its sandbox is known to be gone."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.used = 0
        self.peak = 0
        self._held_for_good = 0
        self._changed = asyncio.Condition()

    @property
    def free(self) -> int:
        return self.capacity - self.used

    async def acquire(self, *, for_good: bool = False) -> None:
        async with self._changed:
            while self.used >= self.capacity:
                if self._held_for_good >= self.capacity:
                    raise NoCapacity("no sandbox slot can become free")
                await self._changed.wait()
            self.used += 1
            self.peak = max(self.peak, self.used)
            self._held_for_good += for_good

    async def release(self) -> None:
        async with self._changed:
            self.used -= 1
            self._changed.notify_all()

    async def forfeit(self) -> None:
        """The sandbox may still exist, so its slot stays taken."""
        async with self._changed:
            self._held_for_good += 1
            self._changed.notify_all()


class OverlapMeter:
    """Measures how many workers really ran at the same moment."""

    def __init__(self) -> None:
        self.peak = 0
        self.overlap_seconds = 0.0
        self._active = 0
        self._since = 0.0

    def _tick(self) -> None:
        now = time.monotonic()
        if self._active > 1:
            self.overlap_seconds += now - self._since
        self._since = now

    @contextmanager
    def working(self) -> Iterator[None]:
        self._tick()
        self._active += 1
        self.peak = max(self.peak, self._active)
        try:
            yield
        finally:
            self._tick()
            self._active -= 1

    def report(self) -> dict[str, float | int]:
        return {
            "peak_parallel_workers": self.peak,
            "overlap_seconds": round(self.overlap_seconds, 3),
        }
