"""Smoke test on real Sprites: one template, two forks, distinct edits, untouched source.

    export SPRITES_TOKEN=...      an organization token, never paste it into a chat or a file
    uv run python infrastructure/smoke.py          says what it would do
    uv run python infrastructure/smoke.py --yes    does it, for a few cents of credit

It removes only the Sprites it created. The receipt on stdout holds ids, results and how long each
kind of call took, no secrets. The times go into the estimate in docs/SPRITES_RUNBOOK.md.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import tempfile
import time
from collections.abc import Awaitable
from pathlib import Path
from statistics import median
from typing import Any

from forkcast.contracts.models import CheckpointRef, SandboxRef
from forkcast.lifecycle import SpritesApi, SpritesApiConfig, SpritesLifecycle, run_policy
from forkcast.lifecycle.treehash import tree_digest

SENTINEL = "sentinel.txt"
DIGEST = Path(sys.modules[tree_digest.__module__].__file__ or "").read_text()


class Smoke:
    def __init__(self, life: SpritesLifecycle, plan_limit: int = 3, patience_s: float = 4) -> None:
        self._life = life
        self._patience = patience_s
        self._limit = plan_limit
        self._experiment = f"exp_smoke{secrets.token_hex(4)}"
        self._started = time.monotonic()
        self._times: dict[str, list[float]] = {}
        self.receipt: dict[str, Any] = {
            "experiment_id": self._experiment,
            "sprites": [],
            "checks": {},
            "observed": {"seconds": {}},
        }

    async def run(self) -> dict[str, Any]:
        existing = len(await self._life.api.list_sprites(""))
        room = self._limit - existing
        if room < 2:
            raise SystemExit(f"{existing} Sprites exist, so there is no room for a fork")
        together = room >= 3
        self.receipt["forks_side_by_side"] = together
        try:
            await self._steps(together)
        finally:
            await self._clean()
        self.receipt["seconds"] = round(time.monotonic() - self._started, 1)
        self.receipt["passed"] = all(self.receipt["checks"].values())
        return self.receipt

    async def _steps(self, together: bool) -> None:
        life = self._life
        source = await self._timed(
            "create", life.create(name="template", experiment_id=self._experiment, labels=[])
        )
        self._note(source)
        await life.set_network_policy(source, run_policy())
        await life.put_file(source, SENTINEL, b"original")
        await self._exec_behaviour(source)
        before = await self._digest(source)
        saved = await self._timed("checkpoint", life.checkpoint(source, "smoke test"))
        self.receipt["checkpoint_id"] = saved.checkpoint_id

        seen = {}
        forks = []
        for name in ("a", "b"):
            fork = await self._fork(source, saved, name)
            forks.append(fork)
            seen[name] = await life.get_file(fork, SENTINEL)
            if not together:
                await self._timed("destroy", life.destroy(fork))
        if together:
            seen = {f.name[-1]: await life.get_file(f, SENTINEL) for f in forks}
        self._check("forks_differ", seen == {"a": b"changed in a", "b": b"changed in b"})
        self._check(
            "fork_ids_differ", len({source.sandbox_id, *(f.sandbox_id for f in forks)}) == 3
        )
        self._check("source_unchanged", await self._digest(source) == before)
        self._check("source_file", await life.get_file(source, SENTINEL) == b"original")

    async def _fork(self, source: SandboxRef, saved: CheckpointRef, name: str) -> SandboxRef:
        fork = await self._timed(
            "fork", self._life.fork(source, saved, name=name, role="candidate", labels=[])
        )
        self._note(fork)
        self._check(f"fork_{name}_starts_clean", await self._read(fork) == b"original")
        await self._life.put_file(fork, SENTINEL, f"changed in {name}".encode())
        if name == "a":
            blocked = await self._life.exec(
                fork, ["curl", "-sS", "-m", "8", "https://example.com"], timeout_s=15
            )
            self._check("fork_has_no_internet", blocked.exit_code != 0)
            await self._reach(fork)
        return fork

    async def _exec_behaviour(self, ref: SandboxRef) -> None:
        for _ in range(9):
            await self._timed("exec", self._life.exec(ref, ["true"]))
        where = await self._life.exec(ref, ["pwd"])
        self._check("exec_uses_the_folder", where.stdout.decode().strip() == ref.workdir)
        raw = await self._life.exec(ref, ["printf", r"\377\000"])
        self._check("exec_keeps_bytes", raw.stdout == b"\xff\x00")
        slow = await self._life.exec(
            ref, ["sh", "-c", "sleep 61.07 & sleep 61.07"], timeout_s=self._patience
        )
        self._check("timeout_reported", slow.timed_out)
        task = asyncio.create_task(self._life.exec(ref, ["sleep", "61.08"]))
        await asyncio.sleep(self._patience)
        task.cancel()
        await asyncio.wait({task})
        left = await self._life.exec(ref, ["pgrep", "-f", "^sleep 61[.]0[78]$"])
        self._check("nothing_left_running", left.exit_code == 1)
        tools = await self._life.exec(
            ref, ["sh", "-c", "python3 --version; git --version; id -un; command -v claude codex"]
        )
        self.receipt["observed"]["tools"] = tools.stdout.decode(errors="replace").splitlines()

    async def _reach(self, fork: SandboxRef) -> None:
        """A sandbox without a grant should not be able to list or change Sprites."""
        ask = ["curl", "-s", "-m", "8", "-o", "/dev/null", "-w", "%{http_code}"]
        reply = await self._life.exec(fork, [*ask, "http://sprite.internal/v1/sprites"])
        code = reply.stdout.decode()
        self.receipt["observed"]["lifecycle_api_from_a_fork"] = code
        self._check("fork_cannot_list_sprites", not code.startswith("2"))

    async def _timed[T](self, what: str, call: Awaitable[T]) -> T:
        started = time.monotonic()
        result = await call
        self._times.setdefault(what, []).append(time.monotonic() - started)
        self.receipt["observed"]["seconds"] = {
            name: round(median(seen), 3) for name, seen in self._times.items()
        }
        return result

    async def _digest(self, ref: SandboxRef) -> str:
        done = await self._life.exec(ref, ["python3", "-I", "-c", DIGEST, ref.workdir])
        if done.exit_code != 0:
            raise RuntimeError(done.stderr.decode(errors="replace")[:300])
        return done.stdout.decode().strip()

    async def _read(self, ref: SandboxRef) -> bytes:
        return await self._life.get_file(ref, SENTINEL)

    async def _clean(self) -> None:
        owned = await self._life.list_owned(self._experiment)
        for ref in sorted(owned, key=lambda r: r.role == "template"):
            await self._timed("destroy", self._life.destroy(ref))
        gone = [not await self._life.exists(r) for r in owned]
        self._check("cleaned_up", all(gone))
        self.receipt["left_behind"] = await self._life.unrecorded(self._experiment)

    def _note(self, ref: SandboxRef) -> None:
        seconds = round(time.monotonic() - self._started, 1)
        self.receipt["sprites"].append(
            {"name": ref.name, "id": ref.sandbox_id, "labels": ref.labels, "after_seconds": seconds}
        )

    def _check(self, name: str, passed: bool) -> None:
        self.receipt["checks"][name] = passed


async def smoke(env: dict[str, str], plan_limit: int = 3) -> dict[str, Any]:
    config = SpritesApiConfig(token=env["SPRITES_TOKEN"])
    api = SpritesApi(config)
    with tempfile.TemporaryDirectory(prefix="forkcast-smoke-") as scratch:
        try:
            return await Smoke(
                SpritesLifecycle(api, Path(scratch, "ledger.json")), plan_limit
            ).run()
        finally:
            await api.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Fork isolation test on real Sprites")
    parser.add_argument("--yes", action="store_true", help="create Sprites and spend credit")
    parser.add_argument("--plan-limit", type=int, default=3, help="Sprites the plan allows")
    args = parser.parse_args()
    if not args.yes:
        print(__doc__)
        return
    if not os.environ.get("SPRITES_TOKEN"):
        raise SystemExit("SPRITES_TOKEN is not set")
    receipt = asyncio.run(smoke(dict(os.environ), args.plan_limit))
    print(json.dumps(receipt, indent=2))
    raise SystemExit(0 if receipt["passed"] else 1)


if __name__ == "__main__":
    main()
