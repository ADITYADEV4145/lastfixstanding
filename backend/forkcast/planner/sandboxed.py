"""Planning inside a short-lived Sprite, for a model connector that admits candidates only."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Protocol

from ..contracts.interfaces import ExecResult, LifecycleError
from ..contracts.models import SandboxRef
from ..workers.adapters import ADAPTERS, AdapterName, CliOptions
from .models import planning_command, read_plan
from .planner import PlannerError

log = logging.getLogger("forkcast.planner")
OWNER_PREFIX = "plan-"
ROOM_S = 120.0


class Rooms(Protocol):
    """The part of SpritesLifecycle that planning needs."""

    async def create(
        self,
        *,
        name: str,
        experiment_id: str,
        labels: Sequence[str],
        role: str = ...,
        services: Mapping[str, Mapping[str, Any]] | None = ...,
    ) -> SandboxRef: ...

    async def set_network_policy(
        self, ref: SandboxRef, rules: Sequence[Mapping[str, Any]]
    ) -> None: ...

    async def exec(
        self,
        ref: SandboxRef,
        argv: Sequence[str],
        *,
        env: Mapping[str, str] | None = ...,
        cwd: str | None = ...,
        stdin: bytes | None = ...,
        timeout_s: float = ...,
        max_output_bytes: int = ...,
    ) -> ExecResult: ...

    async def destroy(self, ref: SandboxRef) -> None: ...

    async def abandoned(self, prefix: str) -> list[SandboxRef]: ...


class SandboxPlanModel:
    """One Sprite for each question, named `fcx-cand-plan-...` so that the connector admits it.

    It exists before any template does, so it never needs a third slot. It gets the prompt and
    nothing of the repository, and it is destroyed whatever happens.
    """

    def __init__(
        self,
        adapter: AdapterName,
        rooms: Rooms,
        resolve: Callable[[SandboxRef], Awaitable[CliOptions]],
        *,
        policy: Sequence[Mapping[str, Any]],
        metered: bool,
        model: str | None = None,
        max_usd_per_call: float | None = None,
    ) -> None:
        self._spec = ADAPTERS[adapter]
        self._rooms = rooms
        self._resolve = resolve
        self._policy = policy
        self._mine: set[str] = set()
        self.metered = metered
        self.max_usd_per_call = max_usd_per_call
        self.model_id: str | None = model

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        owner = f"{OWNER_PREFIX}{secrets.token_hex(4)}"
        self._mine.add(owner)
        try:
            async with asyncio.timeout(ROOM_S):
                await self._sweep()
                room = await self._rooms.create(
                    name="", experiment_id=owner, labels=[], role="candidate", services={}
                )
        except BaseException as exc:
            self._mine.discard(owner)
            if isinstance(exc, TimeoutError):
                raise PlannerError("The planning sandbox was not ready in time.") from exc
            if isinstance(exc, LifecycleError):
                raise PlannerError(f"The planning sandbox could not be made. {exc}") from exc
            raise
        try:
            return await self._ask(room, system, prompt, timeout_s)
        except LifecycleError as exc:
            raise PlannerError(f"Planning in {room.name} failed. {exc}") from exc
        finally:
            await self._remove(room)
            self._mine.discard(owner)

    async def _ask(self, room: SandboxRef, system: str, prompt: str, timeout_s: float) -> str:
        await self._rooms.set_network_policy(room, self._policy)
        await self._rooms.exec(room, ["mkdir", "-p", room.workdir], cwd=_home(room), timeout_s=30)
        options = await self._resolve(room)
        argv, text = planning_command(self._spec, options, system, prompt, self.max_usd_per_call)
        done = await self._rooms.exec(
            room,
            argv,
            env=self._spec.environment(options),
            stdin=text,
            timeout_s=timeout_s,
            max_output_bytes=1_000_000,
        )
        parsed = read_plan(self._spec, done)
        self.model_id = parsed.model or self.model_id
        return parsed.text

    async def _remove(self, room: SandboxRef) -> None:
        """Outlives a cancelled caller. What it cannot remove is swept before the next plan."""
        task = asyncio.ensure_future(self._rooms.destroy(room))
        cancelled = False
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                cancelled = True
        if error := task.exception():
            log.error(
                "%s was not removed and uses a slot: %s. It is tried again before the next plan, "
                "or run infrastructure/sprites_admin.py teardown --keep-hub",
                room.name,
                error,
            )
        if cancelled:
            raise asyncio.CancelledError

    async def _sweep(self) -> None:
        for ref in await self._rooms.abandoned(OWNER_PREFIX):
            if ref.experiment_id not in self._mine:
                log.info("removing %s, left over from an earlier plan", ref.name)
                await self._rooms.destroy(ref)


def _home(ref: SandboxRef) -> str:
    return ref.workdir.rsplit("/", 1)[0]
