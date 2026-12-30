from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ..contracts.interfaces import ExecResult, LifecycleError, LifecycleProvider
from ..contracts.models import SandboxRef
from ..workers.process import run_process
from .config import EngineConfig
from .sandboxes import with_retries
from .store import brief

_SAFE = (
    "-c",
    "safe.directory=*",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.autocrlf=false",
    "-c",
    "core.attributesFile=/dev/null",
)
_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C",
}
# By-products of running the application or its tests. They are never part of a patch.
_BYPRODUCTS = (
    "**/.venv/**",
    "**/__pycache__/**",
    "**/.pytest_cache/**",
    "**/.mypy_cache/**",
    "**/.ruff_cache/**",
    "**/*.pyc",
    "**/*.db",
    "**/*.db-wal",
    "**/*.db-shm",
    "**/*.db-journal",
)
_INDEX = ".git/forkcast-index"
GIT_TIMEOUT_S = 60


class PatchProblem(Exception):
    """The candidate's change cannot be used. This is about the change, not infrastructure."""


@dataclass(frozen=True, slots=True)
class CollectedPatch:
    body: bytes
    tree: str


@dataclass(frozen=True, slots=True)
class PatchFacts:
    changed_paths: list[str]
    lines_added: int
    lines_removed: int
    has_binary: bool


class SandboxGit:
    """Git inside a sandbox, always started by the controller and always as an argument list."""

    def __init__(self, lifecycle: LifecycleProvider, config: EngineConfig) -> None:
        self._lifecycle = lifecycle
        self._config = config

    async def _git(
        self,
        ref: SandboxRef,
        args: Sequence[str],
        *,
        stdin: bytes | None = None,
        index: str | None = None,
        max_output_bytes: int = 1_000_000,
        repeatable: bool = True,
    ) -> ExecResult:
        env = dict(_ENV)
        if index:
            env["GIT_INDEX_FILE"] = f"{ref.workdir.rstrip('/')}/{index}"

        async def attempt() -> ExecResult:
            return await self._lifecycle.exec(
                ref,
                ["git", *_SAFE, *args],
                cwd=ref.workdir,
                env=env,
                stdin=stdin,
                timeout_s=GIT_TIMEOUT_S,
                max_output_bytes=max_output_bytes,
            )

        done = await (with_retries(attempt, self._config) if repeatable else attempt())
        if done.timed_out:
            raise LifecycleError(f"git {args[0]} did not finish in time")
        return done

    async def _text(self, ref: SandboxRef, *args: str, index: str | None = None) -> str:
        done = await self._git(ref, args, index=index)
        if done.exit_code != 0:
            raise LifecycleError(f"git {args[0]} failed: {_detail(done)}")
        return done.stdout.decode("utf-8", "replace").strip()

    async def head(self, ref: SandboxRef) -> str:
        return await self._text(ref, "rev-parse", "--verify", "HEAD^{commit}")

    async def collect(self, ref: SandboxRef, base: str, limit: int) -> CollectedPatch:
        """Every change since `base`, new files and the agent's own commits included."""
        steps: tuple[tuple[str, ...], ...] = (
            ("read-tree", base),
            ("add", "--all", "--", ".", *(f":(exclude,glob){p}" for p in _BYPRODUCTS)),
        )
        for step in steps:
            done = await self._git(ref, step, index=_INDEX)
            if done.exit_code != 0:
                raise PatchProblem(f"the change could not be read: {_detail(done)}")
        done = await self._git(
            ref,
            (
                "diff",
                "--cached",
                "--binary",
                "--full-index",
                "--no-renames",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                base,
            ),
            index=_INDEX,
            max_output_bytes=limit + 1,
        )
        if done.exit_code != 0:
            raise PatchProblem(f"the change could not be read: {_detail(done)}")
        if done.truncated or len(done.stdout) > limit:
            raise PatchProblem(f"the patch is larger than {limit} bytes")
        if not done.stdout:
            raise PatchProblem("the coding agent left no change")
        return CollectedPatch(done.stdout, await self._text(ref, "write-tree", index=_INDEX))

    async def apply(self, ref: SandboxRef, body: bytes, base: str) -> str:
        """Apply to a clean fork and return the git tree it produced."""
        if await self.head(ref) != base:
            raise LifecycleError("the fork does not start from the recorded commit")
        await self._git(ref, ("update-index", "-q", "--refresh"))
        before = await self._git(ref, ("diff-index", "--quiet", "HEAD", "--"))
        if before.exit_code != 0:
            raise LifecycleError("the fork is not clean")
        done = await self._git(
            ref, ("apply", "--index", "--whitespace=nowarn", "-"), stdin=body, repeatable=False
        )
        if done.exit_code != 0:
            raise PatchProblem(f"the patch does not apply to a clean copy: {_detail(done)}")
        return await self._text(ref, "write-tree")


async def describe(body: bytes) -> PatchFacts:
    """Read the numbers from the patch itself, with the controller's git, without applying it."""
    with tempfile.TemporaryDirectory(prefix="forkcast-patch-") as empty:
        done = await run_process(
            ["git", "apply", "--numstat", "-z", "-"],
            cwd=Path(empty),
            env={**_ENV, "GIT_CEILING_DIRECTORIES": str(Path(empty).parent)},
            stdin=body,
            timeout_s=30,
        )
    if done.timed_out or done.exit_code != 0:
        raise PatchProblem(f"the patch is malformed: {_detail(done)}")
    paths: list[str] = []
    added = removed = 0
    binary = False
    for row in done.stdout.decode("utf-8", "replace").split("\0"):
        if not row:
            continue
        plus, minus, path = row.split("\t", 2)
        paths.append(path)
        if plus == "-" or minus == "-":
            binary = True
        else:
            added, removed = added + int(plus), removed + int(minus)
    return PatchFacts(sorted(paths), added, removed, binary)


def _detail(done: ExecResult) -> str:
    text = brief(done.stderr.decode("utf-8", "replace").strip(), 300)
    return text or f"exit code {done.exit_code}"
