"""Keeps the controller's Sprite awake while an experiment runs.

A Sprite sleeps 30 seconds after its last connection or command ends, and a service alone does not
count. The hold is short and renewed, so a crash cannot leave it awake and costing credit.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from ..workers.process import run_process

log = logging.getLogger("forkcast.awake")


class Awake:
    def __init__(
        self, program: str = "sprite-env", *, minutes: int = 10, renew_s: float = 240
    ) -> None:
        self._program = program
        self._minutes = minutes
        self._renew_s = renew_s
        self._following: set[asyncio.Task[None]] = set()

    async def hold(self) -> bool:
        """True when the Sprite promised to stay awake. A failure is logged and never stops work."""
        argv = [self._program, "keep-awake", "--for", f"{self._minutes}m"]
        home = {"HOME": os.environ["HOME"]} if "HOME" in os.environ else {}
        try:
            done = await run_process(argv, cwd=Path("/"), env=home, timeout_s=20)
        except OSError as error:
            log.warning("cannot keep this Sprite awake, %s: %s", self._program, error.strerror)
            return False
        if done.exit_code != 0 or done.timed_out:
            said = done.stderr.decode(errors="replace").strip()[:200]
            log.warning(
                "keep-awake failed (exit %s): %s. Leave the page open in a browser until the run "
                "ends, because an open page keeps the Sprite awake as well",
                done.exit_code,
                said,
            )
            return False
        return True

    def follow(self, busy: Callable[[], Awaitable[bool]]) -> None:
        task = asyncio.create_task(self._renew(busy))
        self._following.add(task)
        task.add_done_callback(self._following.discard)

    async def close(self) -> None:
        tasks = list(self._following)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _renew(self, busy: Callable[[], Awaitable[bool]]) -> None:
        try:
            while await busy():
                await self.hold()
                await asyncio.sleep(self._renew_s)
        except Exception as error:
            log.warning("keeping the Sprite awake ended early: %s", type(error).__name__)
