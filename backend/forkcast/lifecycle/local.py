from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import shutil
import signal
import stat
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path, PurePosixPath

from ..contracts.interfaces import (
    CapacityExceeded,
    ExecResult,
    LifecycleError,
    OwnershipViolation,
    SandboxNotFound,
)
from ..contracts.models import CheckpointRef, ExecutionMode, SandboxRef, new_id
from ..evaluation.keeper import end
from ..leftovers import new_marker, note, sweep_notes
from .errors import InvalidPath
from .ledger import OwnershipLedger
from .names import in_namespace, sandbox_name

RUN_MARKER = "FORKCAST_RUN"
TIMED_OUT = 124


class LocalLifecycle:
    """Sandboxes are folders and commands are ordinary processes of this user.

    Nothing here isolates a command from the rest of the machine. Use it only with code you
    trust, and never present its results as evidence from Fly.io.
    """

    mode = ExecutionMode.LOCAL

    def __init__(
        self,
        data_dir: Path,
        *,
        max_sandboxes: int | None = None,
        search_path: str | None = None,
    ) -> None:
        self._root = data_dir.resolve()
        self._sandboxes = self._root / "sandboxes"
        self._checkpoints = self._root / "checkpoints"
        self._running = self._root / "running"
        for folder in (self._sandboxes, self._checkpoints, self._running):
            folder.mkdir(parents=True, exist_ok=True)
        # A controller that was killed could not end its commands, an agent among them.
        sweep_notes(self._running)
        self._ledger = OwnershipLedger(self._root / "ledger.json")
        self._max = max_sandboxes
        self._path = search_path or os.pathsep.join(
            [str(Path(sys.executable).parent), "/usr/local/bin", "/usr/bin", "/bin"]
        )

    async def create(self, *, name: str, experiment_id: str, labels: Sequence[str]) -> SandboxRef:
        ref = self._new_ref(name, experiment_id, "template", labels)
        home = self._home(ref.name)

        def build() -> None:
            (home / "tmp").mkdir(parents=True)
            Path(ref.workdir).mkdir()

        return await self._provision(ref, build)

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
        home = self._live_home(ref)
        if not argv:
            raise LifecycleError("the command is empty")
        parts = self._parts(ref, cwd or ref.workdir)
        with _walk(home, parts):
            folder = home.joinpath(*parts)
        marker = new_marker(RUN_MARKER)
        note_file = self._running / f"{marker.partition('=')[2]}.json"
        full_env = {
            "PATH": self._path,
            "HOME": str(home),
            "TMPDIR": str(home / "tmp"),
            "LANG": "C.UTF-8",
            **(env or {}),
            RUN_MARKER: marker.partition("=")[2],
        }
        note(note_file, marker)
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=folder,
                env=full_env,
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except FileNotFoundError:
            note_file.unlink(missing_ok=True)
            return ExecResult(127, b"", f"{argv[0]}: not found\n".encode())
        except PermissionError:
            note_file.unlink(missing_ok=True)
            return ExecResult(126, b"", f"{argv[0]}: not executable\n".encode())

        out, err = bytearray(), bytearray()
        cut = False

        async def collect(stream: asyncio.StreamReader, into: bytearray) -> None:
            nonlocal cut
            while chunk := await stream.read(65_536):
                room = max_output_bytes - len(out) - len(err)
                cut = cut or len(chunk) > room
                into.extend(chunk[: max(room, 0)])

        async def feed(writer: asyncio.StreamWriter, data: bytes) -> None:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                writer.write(data)
                await writer.drain()
            writer.close()

        assert process.stdout is not None and process.stderr is not None  # noqa: S101
        readers = [
            asyncio.create_task(collect(process.stdout, out)),
            asyncio.create_task(collect(process.stderr, err)),
        ]
        if stdin is not None and process.stdin is not None:
            readers.append(asyncio.create_task(feed(process.stdin, stdin)))
        timed_out = False
        try:
            async with asyncio.timeout(timeout_s):
                # process.wait() also waits for whoever inherited the pipes.
                while process.returncode is None:  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
        except TimeoutError:
            timed_out = True
        finally:
            await _finish(lambda: _kill_run(process.pid, marker))
            await asyncio.shield(process.wait())
            note_file.unlink(missing_ok=True)
            await asyncio.wait(readers, timeout=5)
            for reader in readers:
                reader.cancel()
        code = TIMED_OUT if timed_out else process.returncode
        if code is None:
            raise LifecycleError("the command has no exit code")
        # A shell reports death by signal as 128 plus the signal, and so does a Sprite.
        code = 128 - code if code < 0 else code
        return ExecResult(code, bytes(out), bytes(err), truncated=cut, timed_out=timed_out)

    async def put_file(self, ref: SandboxRef, path: str, data: bytes, mode: int = 0o644) -> None:
        home, parts = self._live_home(ref), self._parts(ref, path)
        if not parts:
            raise InvalidPath("the path names the sandbox itself")
        with _walk(home, parts[:-1], create=True) as folder:
            staged = f".forkcast-{secrets.token_hex(6)}"
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(staged, flags, 0o600, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
                    os.fchmod(out.fileno(), mode & 0o777)
                os.replace(staged, parts[-1], src_dir_fd=folder, dst_dir_fd=folder)
            except OSError as error:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(staged, dir_fd=folder)
                raise InvalidPath(f"{path} cannot be written") from error

    async def get_file(self, ref: SandboxRef, path: str, max_bytes: int = 5_000_000) -> bytes:
        home, parts = self._live_home(ref), self._parts(ref, path)
        if not parts:
            raise InvalidPath("the path names the sandbox itself")
        with _walk(home, parts[:-1]) as folder:
            try:
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            except OSError as error:
                raise InvalidPath(f"{path} is missing or is a link") from error
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                    raise InvalidPath(f"{path} is not a regular file")
                data = source.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise InvalidPath(f"{path} is larger than {max_bytes} bytes")
        return data

    async def checkpoint(self, ref: SandboxRef, comment: str) -> CheckpointRef:
        """Copies the folder as it is. Stop anything that writes to it first."""
        home = self._live_home(ref)
        checkpoint_id = new_id("lcp")
        target = self._checkpoints / ref.name / checkpoint_id

        def copy() -> None:
            try:
                _copy_tree(home, target)
                (target.parent / f"{checkpoint_id}.txt").write_text(comment[:512])
            except BaseException:
                shutil.rmtree(target, ignore_errors=True)
                raise

        await _finish(copy)
        return CheckpointRef(checkpoint_id=checkpoint_id, source_sandbox=ref.name, mode=self.mode)

    async def fork(
        self,
        source: SandboxRef,
        checkpoint: CheckpointRef,
        *,
        name: str,
        role: str,
        labels: Sequence[str],
    ) -> SandboxRef:
        self._ledger.require(source)
        if checkpoint.source_sandbox != source.name or checkpoint.mode is not self.mode:
            raise OwnershipViolation("the checkpoint does not belong to the source sandbox")
        saved = self._checkpoints / source.name / checkpoint.checkpoint_id
        if not checkpoint.checkpoint_id.startswith("lcp_") or not saved.is_dir():
            raise SandboxNotFound("the checkpoint does not exist")
        ref = self._new_ref(name, source.experiment_id, role, labels)
        return await self._provision(ref, lambda: _copy_tree(saved, self._home(ref.name)))

    async def exists(self, ref: SandboxRef) -> bool:
        return self._ledger.knows(ref.name) and self._home(ref.name).is_dir()

    async def stop(self, ref: SandboxRef) -> None:
        """Commands never outlive their exec call here, so there is nothing left to stop."""
        self._ledger.require(ref)

    async def destroy(self, ref: SandboxRef) -> None:
        if not in_namespace(ref):
            raise OwnershipViolation(f"{ref.name} is outside the experiment's names")
        self._ledger.require(ref)

        def remove() -> None:
            for folder in (self._home(ref.name), self._checkpoints / ref.name):
                if folder.exists():
                    shutil.rmtree(folder)

        await _finish(remove)
        self._ledger.mark_destroyed(ref)

    async def list_owned(self, experiment_id: str) -> list[SandboxRef]:
        return [e.ref for e in self._ledger.entries(experiment_id)]

    def _home(self, name: str) -> Path:
        return self._sandboxes / name

    def _live_home(self, ref: SandboxRef) -> Path:
        self._ledger.require(ref)
        home = self._home(ref.name)
        if not home.is_dir():
            raise SandboxNotFound(f"{ref.name} does not exist")
        return home

    def _new_ref(
        self, name: str, experiment_id: str, role: str, labels: Sequence[str]
    ) -> SandboxRef:
        full = sandbox_name(role, experiment_id, name)
        return SandboxRef.model_validate(
            {
                "name": full,
                "sandbox_id": new_id("lsb"),
                "mode": self.mode,
                "workdir": str(self._home(full) / "repo"),
                "labels": list(labels),
                "experiment_id": experiment_id,
                "role": role,
            }
        )

    async def _provision(self, ref: SandboxRef, build: Callable[[], None]) -> SandboxRef:
        if self._max is not None and self._ledger.open_count() >= self._max:
            raise CapacityExceeded(f"{self._max} sandboxes already exist")
        self._ledger.begin(ref)
        try:
            await _finish(build)
        except BaseException:
            await _finish(lambda: shutil.rmtree(self._home(ref.name), ignore_errors=True))
            self._ledger.mark_destroyed(ref)
            raise
        self._ledger.confirm(ref)
        return ref

    def _parts(self, ref: SandboxRef, path: str) -> tuple[str, ...]:
        """Path components below the sandbox folder. Links are refused later, on the real walk."""
        if "\0" in path:
            raise InvalidPath("the path holds a null byte")
        wanted = PurePosixPath(path)
        if ".." in wanted.parts:
            raise InvalidPath(f"{path} climbs out of its folder")
        full = wanted if wanted.is_absolute() else PurePosixPath(ref.workdir) / wanted
        try:
            return full.relative_to(PurePosixPath(str(self._home(ref.name)))).parts
        except ValueError:
            raise InvalidPath(f"{path} is outside the sandbox") from None


@contextlib.contextmanager
def _walk(root: Path, parts: Sequence[str], *, create: bool = False) -> Iterator[int]:
    """Opens the folder one component at a time, so no link can redirect the last step."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    try:
        for part in parts:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o755, dir_fd=fd)
            try:
                child = os.open(part, flags, dir_fd=fd)
            except OSError as error:
                raise InvalidPath(f"{part} is missing, a link or not a folder") from error
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _copy_tree(source: Path, target: Path) -> None:
    def skip(folder: str, _: list[str]) -> set[str]:
        return {"tmp"} if Path(folder) == source else set()

    shutil.copytree(source, target, symlinks=True, ignore=skip)
    (target / "tmp").mkdir()


def _kill_run(pid: int, marker: str) -> None:
    """Kills the process group, then anything that left the group but kept the marker."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)
    end(marker)


async def _finish[T](work: Callable[[], T]) -> T:
    """Runs blocking work to its end even when the caller is cancelled, so no half copy lingers."""
    task = asyncio.create_task(asyncio.to_thread(work))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        raise
