from __future__ import annotations

import asyncio
import base64
import logging
import re
import secrets
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from ..contracts.interfaces import (
    ExecResult,
    LifecycleError,
    OwnershipViolation,
    SandboxNotFound,
)
from ..contracts.models import CheckpointRef, ExecutionMode, SandboxRef
from ..evaluation import keeper
from .client import MAX_EXEC_OUTPUT, MAX_EXEC_SECONDS, Json, SpritesApi, check_argv
from .errors import InvalidPath, ProviderBusy, StreamInterrupted
from .ledger import OwnershipLedger
from .names import PREFIX, belongs, experiment_label, in_namespace, sandbox_name
from .network import app_services, run_policy

log = logging.getLogger("lastfix.lifecycle")

CONTROLLER_LABEL = "lastfix-controller"
# Fly.io puts this on every Sprite. A token with a name prefix may not choose labels of its own.
ANY_SPRITE = "sprite.cluster:default"
RUN_MARKER = "LASTFIX_RUN"
MEASURING_ROLES = frozenset({"control", "evaluation"})
CHUNK = 8_000
CHUNKS_PER_CALL = 48
MAX_UPLOAD = 16_000_000

# All four scripts are constants. Anything that varies arrives as a positional argument.
_CHECK_PATH = """
home=$(realpath -e -- "$1") || exit 44
path=$home/$2
parent=${path%/*}
"""
_WRITE = (
    _CHECK_PATH
    + """
trap 'rm -f -- "$3" "$3.raw"' EXIT
probe=$parent
while [ ! -e "$probe" ] && [ ! -L "$probe" ]; do probe=${probe%/*}; done
[ "$(realpath -e -- "$probe")" = "$probe" ] || exit 45
mkdir -p -- "$parent" || exit 46
[ ! -d "$path" ] || exit 46
base64 -d <"$3" >"$3.raw" && chmod "$4" "$3.raw" && mv -fT -- "$3.raw" "$path" || exit 46
"""
)
_READ = (
    _CHECK_PATH
    + """
[ "$(realpath -e -- "$path")" = "$path" ] || exit 45
[ -f "$path" ] || exit 45
[ "$(stat -c %s -- "$path")" -le "$3" ] || exit 47
exec cat -- "$path"
"""
)
_WITH_STDIN = 'f=$1; shift; exec 3<"$f"; rm -f -- "$f"; exec "$@" <&3 3<&-'
# One grep for all processes. The first line fails where grep cannot do it, because an empty answer
# would otherwise look like success.
KEEPER = Path(keeper.__file__).read_text()
_KILL_MARKED = """
printf 'a\\0b' | grep -qzxF b || exit 2
for pass in 1 2 3; do
  found=$(grep -lzxF -- "$1" /proc/[0-9]*/environ 2>/dev/null)
  [ -n "$found" ] || exit 0
  for entry in $found; do
    pid=${entry#/proc/}
    kill -KILL "${pid%/environ}" 2>/dev/null
  done
  sleep 0.1
done
exit 1
"""


@dataclass(frozen=True, slots=True)
class SpritesSettings:
    home: str = "/home/sprite"
    controller_label: str = CONTROLLER_LABEL
    services: Mapping[str, Mapping[str, Any]] = field(default_factory=app_services)
    # Forks inherit the template's rules, which let candidates reach their model. These roles run
    # a patch and have no business there. None keeps the inherited rules.
    measuring_policy: Sequence[Mapping[str, Any]] | None = field(default_factory=run_policy)
    # For the case that a fork does not keep the services its template was made with.
    services_on_fork: bool = False
    # Needs an organization admin's token, because a restricted one may not change labels.
    relabel_forks: bool = False
    delete_wait_s: float = 30.0
    poll_s: float = 1.0


class SpritesLifecycle:
    """Sandboxes on Fly.io Sprites 2.

    A command is cancelled by cancelling the task that awaits `exec`. The remote side is then
    killed through its exec session and by a sweep for the marker every descendant inherits. If
    the sweep cannot confirm that, the Sprite is stopped, because that ends every process in it.
    """

    mode = ExecutionMode.SPRITES

    def __init__(
        self, api: SpritesApi, ledger_path: Path, settings: SpritesSettings | None = None
    ) -> None:
        self.api = api
        self.settings = settings or SpritesSettings()
        self._ledger = OwnershipLedger(ledger_path)
        self._cleanup: set[asyncio.Task[Any]] = set()

    async def create(
        self,
        *,
        name: str,
        experiment_id: str,
        labels: Sequence[str],
        role: str = "template",
        services: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> SandboxRef:
        """Only the name is sent. A token with a name prefix may choose nothing else here."""
        ref = self._draft(name, experiment_id, role, self._labels(experiment_id, labels))
        offered = self.settings.services if services is None else services
        ref = await self._provision(ref, self.api.create_sprite({"name": ref.name}))
        try:
            for service, definition in offered.items():
                await self.api.put_service(ref.name, service, dict(definition))
        except BaseException:
            await self._finish(self.destroy(ref))
            raise
        return ref

    async def exec(
        self,
        ref: SandboxRef,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        stdin: bytes | None = None,
        timeout_s: float = 60,
        max_output_bytes: int = 1_000_000,
    ) -> ExecResult:
        self._ledger.require(ref)
        if timeout_s > MAX_EXEC_SECONDS - 15:
            raise LifecycleError(
                f"a Sprite command may take {MAX_EXEC_SECONDS - 15} s at most, not {timeout_s:g}"
            )
        folder = self._absolute(ref, cwd) if cwd else ref.workdir
        command = list(argv)
        check_argv(command)
        if stdin is not None:
            staged = await self._upload(ref, stdin)
            decode = 'base64 -d <"$1" >"$1.raw" && rm -f -- "$1"'
            await self._must(ref, ["sh", "-c", decode, "sh", staged], "store the input")
            command = ["sh", "-c", _WITH_STDIN, "sh", f"{staged}.raw", *command]
        return await self._run(ref, command, folder, env, timeout_s, max_output_bytes)

    async def put_file(self, ref: SandboxRef, path: str, data: bytes, mode: int = 0o644) -> None:
        """Goes through exec, because the file endpoint is deprecated and leaves root-owned files.

        The content therefore passes through command arguments. Do not use it for secrets.
        """
        self._ledger.require(ref)
        relative = self._relative(ref, path)
        staged = await self._upload(ref, data)
        argv = ["sh", "-c", _WRITE, "sh", self.settings.home, relative, staged, f"{mode & 0o777:o}"]
        await self._must(ref, argv, f"write {path}")

    async def get_file(self, ref: SandboxRef, path: str, max_bytes: int = 5_000_000) -> bytes:
        self._ledger.require(ref)
        relative = self._relative(ref, path)
        limit = min(max_bytes, MAX_EXEC_OUTPUT)
        argv = ["sh", "-c", _READ, "sh", self.settings.home, relative, str(limit)]
        return (await self._must(ref, argv, f"read {path}", limit)).stdout

    async def checkpoint(self, ref: SandboxRef, comment: str) -> CheckpointRef:
        self._ledger.require(ref)
        wanted = f"lastfix-{secrets.token_hex(8)}"
        try:
            events = await self.api.create_checkpoint(ref.name, wanted, comment)
        except StreamInterrupted:
            events = []
        reported = [m.group(1) for e in events if (m := re.search(r"\bID:\s*(\S+)", _text(e)))]
        saved = {str(c["id"]) for c in await self.api.list_checkpoints(ref.name)}
        final = reported[-1] if reported else wanted
        if final not in saved:
            raise StreamInterrupted(
                f"checkpoint {final} was asked for on {ref.name} but is not in its list. "
                "Look at the Sprite's checkpoints in the Fly.io dashboard"
            )
        log.info("checkpoint %s of %s is saved", final, ref.name)
        return CheckpointRef(checkpoint_id=final, source_sandbox=ref.name, mode=self.mode)

    async def fork(
        self,
        source: SandboxRef,
        checkpoint: CheckpointRef,
        *,
        name: str,
        role: str,
        labels: Sequence[str],
    ) -> SandboxRef:
        """A fork inherits its source's labels. The returned labels are the ones it really has."""
        self._ledger.require(source)
        if checkpoint.source_sandbox != source.name or checkpoint.mode is not self.mode:
            raise OwnershipViolation("the checkpoint does not belong to the source sandbox")
        wanted = self._labels(source.experiment_id, labels)
        ref = self._draft(name, source.experiment_id, role, wanted)
        call = self.api.fork_sprite(source.name, checkpoint.checkpoint_id, ref.name)
        ref = await self._provision(ref, call)
        try:
            if role in MEASURING_ROLES and self.settings.measuring_policy is not None:
                await self.set_network_policy(ref, self.settings.measuring_policy)
            if role in MEASURING_ROLES and self.settings.services_on_fork:
                for service, definition in self.settings.services.items():
                    await self.api.put_service(ref.name, service, dict(definition))
            if self.settings.relabel_forks and set(ref.labels) != set(wanted):
                body = await self.api.set_labels(ref.name, wanted)
                ref = ref.model_copy(update={"labels": _labels_of(body) or wanted})
                self._ledger.confirm(ref)
        except BaseException:
            await self._finish(self.destroy(ref))
            raise
        return ref

    async def exists(self, ref: SandboxRef) -> bool:
        try:
            body = await self.api.get_sprite(ref.name)
        except SandboxNotFound:
            return False
        return body.get("status") != "deleting" and _id_of(body) == ref.sandbox_id

    async def stop(self, ref: SandboxRef) -> None:
        self._ledger.require(ref)
        await self.api.stop_sprite(ref.name)

    async def destroy(self, ref: SandboxRef) -> None:
        if not in_namespace(ref):
            raise OwnershipViolation(f"{ref.name} is outside the experiment's names")
        entry = self._ledger.require(ref)
        if entry.state == "destroyed":
            return
        try:
            body = await self.api.get_sprite(ref.name)
            if entry.state == "live" and _id_of(body) != entry.ref.sandbox_id:
                raise OwnershipViolation(f"{ref.name} now belongs to another Sprite")
            if self.settings.controller_label in _labels_of(body):
                raise OwnershipViolation(f"{ref.name} carries the controller's label")
            await self.api.delete_sprite(ref.name)
            await self._wait_until_gone(ref.name)
        except SandboxNotFound:
            pass
        self._ledger.mark_destroyed(ref)
        log.info("%s is deleted", ref.name)

    async def list_owned(self, experiment_id: str) -> list[SandboxRef]:
        """What the ledger recorded and Fly.io still has, half-made Sprites included."""
        owned = []
        for entry in self._ledger.entries(experiment_id):
            try:
                body = await self.api.get_sprite(entry.ref.name)
            except SandboxNotFound:
                self._ledger.mark_destroyed(entry.ref)
                continue
            ref = entry.ref
            if entry.state == "creating":
                ref = self._as_built(ref, body)
                self._ledger.confirm(ref)
            if _id_of(body) == ref.sandbox_id:
                owned.append(ref)
        return owned

    async def abandoned(self, prefix: str) -> list[SandboxRef]:
        """Sandboxes of owners that begin with `prefix` and were never seen to be gone."""
        owners = self._ledger.owners(prefix)
        return [ref for owner in owners for ref in await self.list_owned(owner)]

    async def unrecorded(self, experiment_id: str) -> list[str]:
        """Sprites named like this experiment that the ledger does not know. Never deleted here."""
        names = [str(s["name"]) for s in await self.api.list_sprites(PREFIX)]
        return [n for n in names if belongs(n, experiment_id) and not self._ledger.knows(n)]

    async def set_network_policy(self, ref: SandboxRef, rules: Sequence[Mapping[str, Any]]) -> None:
        self._ledger.require(ref)
        if not rules:
            raise LifecycleError(f"an empty policy would open the internet to {ref.name}")
        await self.api.set_network_policy(ref.name, rules)

    async def kill_marked(self, ref: SandboxRef, marker: str) -> bool:
        """SIGKILL for every process whose environment holds `marker`. True once none is left."""
        self._ledger.require(ref)
        sweep = await self.api.exec(
            ref.name, ["sh", "-c", _KILL_MARKED, "sh", marker], user="root", timeout_s=20
        )
        return sweep.exit_code == 0

    async def end_family(self, ref: SandboxRef, marker: str, python: str) -> bool:
        """`kill_marked`, and also what a marked program started without the marker."""
        self._ledger.require(ref)
        argv = [python, "-I", "-c", KEEPER, "end", marker]
        sweep = await self.api.exec(ref.name, argv, user="root", timeout_s=20)
        return sweep.exit_code == 0 or await self.kill_marked(ref, marker)

    async def _run(
        self,
        ref: SandboxRef,
        command: Sequence[str],
        folder: str,
        env: Mapping[str, str] | None,
        timeout_s: float,
        max_output_bytes: int,
    ) -> ExecResult:
        marker = f"{RUN_MARKER}={secrets.token_hex(12)}"
        # coreutils timeout signals its whole process group, the API's own limit is the backstop.
        guard = ["env", marker, "timeout", "-k", "5", f"{timeout_s:g}s"]
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            result = await self.api.exec(
                ref.name,
                [*guard, *command],
                cwd=folder,
                env=env,
                timeout_s=timeout_s + 10,
                max_output_bytes=max_output_bytes,
            )
        except asyncio.CancelledError:
            await self._finish(self._kill(ref, marker))
            raise
        except (StreamInterrupted, ProviderBusy) as error:
            if not (isinstance(error, ProviderBusy) and error.refused):
                await self._finish(self._kill(ref, marker))
            raise
        late = loop.time() - started >= timeout_s
        if result.timed_out or (late and result.exit_code in {124, 137}):
            await self._finish(self._kill(ref, marker))
            return ExecResult(124, result.stdout, result.stderr, result.truncated, timed_out=True)
        return result

    async def _kill(self, ref: SandboxRef, marker: str) -> None:
        try:
            for session in await self.api.list_exec_sessions(ref.name):
                if marker in str(session.get("command", "")):
                    await self.api.kill_exec_session(ref.name, str(session["id"]))
        except LifecycleError as error:
            log.warning("could not signal the exec session on %s: %s", ref.name, error)
        try:
            if await self.kill_marked(ref, marker):
                return
        except LifecycleError as error:
            log.warning("could not sweep %s: %s", ref.name, error)
        log.warning("stopping %s, because its command may still be running", ref.name)
        await self.api.stop_sprite(ref.name)

    async def _upload(self, ref: SandboxRef, data: bytes) -> str:
        """Leaves the data in the sandbox as base64 text and returns that file's path."""
        if len(data) > MAX_UPLOAD:
            raise InvalidPath(f"a file may hold {MAX_UPLOAD} bytes at most")
        text = base64.b64encode(data).decode()
        staged = f"{self.settings.home}/.lastfix-{secrets.token_hex(8)}"
        pieces = [text[i : i + CHUNK] for i in range(0, len(text), CHUNK)] or [""]
        append = 'umask 077; f=$1; shift; printf %s "$@" >>"$f"'
        for i in range(0, len(pieces), CHUNKS_PER_CALL):
            argv = ["sh", "-c", append, "sh", staged, *pieces[i : i + CHUNKS_PER_CALL]]
            await self._must(ref, argv, "upload")
        return staged

    async def _must(
        self, ref: SandboxRef, argv: Sequence[str], what: str, max_output_bytes: int = 65_536
    ) -> ExecResult:
        home = self.settings.home
        result = await self._run(ref, argv, home, None, 60, max_output_bytes)
        if result.exit_code in {44, 45, 47}:
            reason = "is too large" if result.exit_code == 47 else "is missing or passes a link"
            raise InvalidPath(f"could not {what} on {ref.name}: the path {reason}")
        if result.exit_code != 0 or result.truncated:
            detail = result.stderr.decode(errors="replace")[:300]
            why = "was cut off" if result.truncated else f"ended with exit code {result.exit_code}"
            raise LifecycleError(f"could not {what} on {ref.name}, it {why}: {detail}")
        return result

    async def _provision(self, ref: SandboxRef, call: Awaitable[Json]) -> SandboxRef:
        try:
            self._ledger.begin(ref)
        except OwnershipViolation:
            if asyncio.iscoroutine(call):
                call.close()
            raise
        started = asyncio.get_running_loop().time()
        log.info("making %s", ref.name)
        try:
            body = await call
        except asyncio.CancelledError:
            await self._finish(self._discard(ref))
            raise
        except (StreamInterrupted, ProviderBusy) as error:
            if isinstance(error, ProviderBusy) and error.refused:
                self._ledger.mark_destroyed(ref)
                raise
            body = await self._look_again(ref, error)
        except LifecycleError:
            await self._settle_failure(ref)
            raise
        built = self._as_built(ref, body)
        self._ledger.confirm(built)
        if self.settings.controller_label in built.labels:
            await self.api.delete_sprite(built.name)
            self._ledger.mark_destroyed(built)
            raise OwnershipViolation(
                f"{built.name} inherited the label {self.settings.controller_label} and was removed"
            )
        log.info("%s is ready after %.1f s", ref.name, asyncio.get_running_loop().time() - started)
        return built

    async def _look_again(self, ref: SandboxRef, error: LifecycleError) -> Json:
        """The answer was lost, so ask what really happened before saying it failed."""
        for _ in range(3):
            try:
                body = await self.api.get_sprite(ref.name)
            except SandboxNotFound:
                await asyncio.sleep(self.settings.poll_s)
                continue
            if body.get("status") not in {"error", "deleting"}:
                return body
            break
        raise error

    async def _settle_failure(self, ref: SandboxRef) -> None:
        """Frees the name when nothing was made. Otherwise the ledger keeps it for cleanup."""
        try:
            await self.api.get_sprite(ref.name)
        except SandboxNotFound:
            self._ledger.mark_destroyed(ref)
        except LifecycleError as error:
            log.warning("could not check %s after a failure: %s", ref.name, error)

    async def _discard(self, ref: SandboxRef) -> None:
        for _ in range(3):
            try:
                await self.api.delete_sprite(ref.name)
                self._ledger.mark_destroyed(ref)
                return
            except SandboxNotFound:
                await asyncio.sleep(self.settings.poll_s)
        log.warning(
            "%s was cancelled while being made. It stays in the ledger and is removed by the next "
            "clean-up, or by infrastructure/sprites_admin.py teardown --keep-hub",
            ref.name,
        )

    async def _wait_until_gone(self, name: str) -> None:
        """A Sprite holds its place in the plan until the deletion finishes."""
        waited = 0.0
        while waited < self.settings.delete_wait_s:
            await self.api.get_sprite(name)
            await asyncio.sleep(self.settings.poll_s)
            waited += self.settings.poll_s
        log.warning(
            "%s is still being deleted after %g s. The next Sprite may be refused until it is gone",
            name,
            self.settings.delete_wait_s,
        )

    async def _finish(self, work: Awaitable[Any]) -> None:
        """Cleanup outlives the cancelled caller and never replaces the error that led to it."""
        task = asyncio.ensure_future(work)
        self._cleanup.add(task)
        task.add_done_callback(self._cleanup.discard)
        done, _ = await asyncio.wait({task}, timeout=60)
        for finished in done:
            if error := finished.exception():
                log.error("cleaning up failed: %s", error)
        if not done:
            log.error("cleaning up takes more than a minute and goes on in the background")

    def _draft(self, name: str, experiment_id: str, role: str, labels: list[str]) -> SandboxRef:
        return SandboxRef.model_validate(
            {
                "name": sandbox_name(role, experiment_id, name),
                "sandbox_id": "",
                "mode": self.mode,
                "workdir": f"{self.settings.home}/repo",
                "labels": labels,
                "experiment_id": experiment_id,
                "role": role,
            }
        )

    def _as_built(self, ref: SandboxRef, body: Json) -> SandboxRef:
        if body.get("name") != ref.name:
            raise StreamInterrupted("the answer describes another Sprite")
        update = {"sandbox_id": _id_of(body), "labels": _labels_of(body)}
        return ref.model_copy(update=update)

    def _labels(self, experiment_id: str, labels: Sequence[str]) -> list[str]:
        if self.settings.controller_label in labels:
            raise OwnershipViolation("a sandbox may not carry the controller's label")
        return list(dict.fromkeys([experiment_label(experiment_id), *labels]))

    def _absolute(self, ref: SandboxRef, path: str) -> str:
        return str(PurePosixPath(self.settings.home) / self._relative(ref, path, allow_home=True))

    def _relative(self, ref: SandboxRef, path: str, *, allow_home: bool = False) -> str:
        wanted = PurePosixPath(path)
        if "\0" in path or ".." in wanted.parts:
            raise InvalidPath(f"{path!r} climbs out of its folder")
        full = wanted if wanted.is_absolute() else PurePosixPath(ref.workdir) / wanted
        try:
            relative = str(full.relative_to(self.settings.home))
        except ValueError:
            raise InvalidPath(f"{path} is outside the sandbox home") from None
        if relative == "." and not allow_home:
            raise InvalidPath("the path names the sandbox itself")
        return relative


def _text(event: Json) -> str:
    return str(event.get("data") or "")


def _id_of(body: Json) -> str:
    value = body.get("id")
    if not value:
        raise StreamInterrupted("the answer has no Sprite id")
    return str(value)


def _labels_of(body: Json) -> list[str]:
    return [str(label) for label in body.get("labels") or []]
