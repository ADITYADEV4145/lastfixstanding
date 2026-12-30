from __future__ import annotations

import asyncio
import io
import secrets
import tarfile
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..contracts.interfaces import ExecResult, LifecycleError
from ..contracts.models import ExecutionMode, SandboxRef, StoreState
from ..security.redact import redact
from .sprites import SpritesLifecycle
from .template import SUBTREE

READY_LINE = "Application startup complete"
APP_MARKER = "FORKCAST_APP"
MAX_DATABASE = 5_000_000

# Reads the trial's database files, not the application's opinion of them.
_PACK = """
cd -- "$1" || exit 1
set -- lastdrop.db
for extra in lastdrop.db-wal lastdrop.db-journal; do [ -f "$extra" ] && set -- "$@" "$extra"; done
exec tar -cf - -- "$@"
"""
_LAUNCH = 'log=$1; shift; exec "$@" >"$log" 2>&1'
_WAIT_READY = """
turns=0
while [ $turns -lt "$3" ]; do
  [ "$(grep -c -- "$4" "$1" 2>/dev/null)" -ge "$2" ] 2>/dev/null && exit 0
  sleep 0.1
  turns=$((turns + 1))
done
exit 1
"""


class ApplicationStartError(LifecycleError):
    """The patched application did not build or did not become healthy."""

    code = "application_start"


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    service: str = "lastdrop"
    port: int = 8000
    # The service proxy may not reach a loopback listener. Grants decide who can connect.
    bind_host: str = "0.0.0.0"  # noqa: S104
    start_timeout_s: float = 30.0
    lifetime_s: float = 570.0
    # Raised classes, so the evaluator can keep telling a broken patch from broken machinery.
    application_error: type[Exception] = ApplicationStartError
    infrastructure_error: type[Exception] = LifecycleError


StoreReader = Callable[[Path, int], StoreState]


class SpritesRuntimeFactory:
    """Runs the patched application in its evaluation fork. Not yet exercised on Fly.io.

    `read_store` parses a database copy on the controller. The charges stay with the evaluator,
    which owns the authoriser's ledger.
    """

    def __init__(
        self,
        lifecycle: SpritesLifecycle,
        *,
        read_store: StoreReader,
        tree_digest: Callable[[SandboxRef], Awaitable[str]],
        settings: RuntimeSettings | None = None,
        http: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._lifecycle = lifecycle
        self._read_store = read_store
        self._tree_digest = tree_digest
        self._settings = settings or RuntimeSettings()
        self._http = http or (lambda: httpx.AsyncClient(timeout=5, trust_env=False))

    async def open(self, sandbox: SandboxRef, authoriser_url: str) -> SpritesRuntime:
        """`authoriser_url` has to be an address the fork can reach, see `hub_service_url`."""
        if sandbox.mode is not ExecutionMode.SPRITES:
            raise self._settings.infrastructure_error("this runtime only opens Sprites")
        return SpritesRuntime(
            self._lifecycle,
            sandbox,
            authoriser_url,
            await self._tree_digest(sandbox),
            self._read_store,
            self._settings,
            self._http,
        )


class SpritesRuntime:
    mode = ExecutionMode.SPRITES

    def __init__(
        self,
        lifecycle: SpritesLifecycle,
        sandbox: SandboxRef,
        authoriser_url: str,
        source_tree_sha256: str,
        read_store: StoreReader,
        settings: RuntimeSettings,
        http: Callable[[], httpx.AsyncClient],
    ) -> None:
        self._lifecycle = lifecycle
        self._ref = sandbox
        self._authoriser_url = authoriser_url
        self._read_store = read_store
        self._settings = settings
        self._http = http
        self._app = f"{sandbox.workdir}/{SUBTREE}"
        self._python = f"{self._app}/.venv/bin/python"
        self._run_dir = f"{sandbox.workdir.rsplit('/', 1)[0]}/trials"
        self._trial = ""
        self._stock = 0
        self._workers = 1
        self._marker = ""
        self._server: asyncio.Task[ExecResult] | None = None
        self.source_tree_sha256 = source_tree_sha256
        self.base_url = service_url(settings.service, sandbox.name)

    async def start(self, *, initial_stock: int, server_workers: int) -> None:
        await self.stop()
        self._stock, self._workers = initial_stock, server_workers
        self._trial = f"{self._run_dir}/{secrets.token_hex(6)}"
        await self._helper(["mkdir", "-p", self._trial], "make the trial folder")
        seeded = await self._lifecycle.exec(
            self._ref,
            [self._python, "-m", "app.initdb", "--stock", str(initial_stock)],
            cwd=self._app,
            env=self._env(),
            timeout_s=self._settings.start_timeout_s,
        )
        database = await self._lifecycle.exec(self._ref, ["test", "-f", self._env()["LASTDROP_DB"]])
        if seeded.exit_code != 0 or database.exit_code != 0:
            tail = redact(seeded.stderr.decode(errors="replace").strip(), 400)
            raise self._settings.application_error(f"the shop could not be seeded: {tail}")
        packed = await self._pack()
        try:
            state = await asyncio.to_thread(self._parse, packed)
        except Exception as error:
            detail = f"the seeded shop is unusable: {error}"
            raise self._settings.application_error(detail) from error
        if state.stock != initial_stock or state.orders:
            raise self._settings.application_error("the seeded shop is not the approved one")
        await self._launch()

    async def kill_and_restart(self) -> None:
        if self._server is None or self._server.done():
            raise self._settings.infrastructure_error("the application was not running")
        await self._kill()
        await self._launch()

    async def read_state(self) -> StoreState:
        return await asyncio.to_thread(self._parse, await self._pack())

    async def _pack(self) -> bytes:
        """Two equal copies in a row mean that nothing was written in between."""
        previous = b""
        for _ in range(6):
            packed = await self._helper(["sh", "-c", _PACK, "sh", self._trial], "copy the store")
            if packed == previous:
                return packed
            previous = packed
        raise self._settings.infrastructure_error("the store kept changing while it was copied")

    async def stop(self) -> None:
        if self._server is not None:
            await self._kill()

    async def _launch(self) -> None:
        self._marker = f"{APP_MARKER}={secrets.token_hex(12)}"
        log = f"{self._trial}/server.log"
        await self._helper(["rm", "-f", log], "clear the log")
        argv = [self._python, "-m", "uvicorn", "app.main:app", "--host", self._settings.bind_host]
        argv += ["--port", str(self._settings.port), "--workers", str(self._workers)]
        argv += ["--no-access-log"]
        key, value = self._marker.split("=")
        # The open exec also keeps the Sprite awake for as long as the trial runs.
        self._server = asyncio.create_task(
            self._lifecycle.exec(
                self._ref,
                ["sh", "-c", _LAUNCH, "sh", log, *argv],
                cwd=self._app,
                env={**self._env(), key: value},
                timeout_s=self._settings.lifetime_s,
            )
        )
        try:
            await self._wait_healthy(self._server, log)
        except BaseException:
            await self.stop()
            raise

    async def _wait_healthy(self, server: asyncio.Task[ExecResult], log: str) -> None:
        limit = self._settings.start_timeout_s
        turns = str(int(limit * 10))
        waiting = asyncio.create_task(
            self._lifecycle.exec(
                self._ref,
                ["sh", "-c", _WAIT_READY, "sh", log, str(self._workers), turns, READY_LINE],
                timeout_s=limit + 10,
            )
        )
        try:
            await asyncio.wait({waiting, server}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if not waiting.done():
                waiting.cancel()
                await asyncio.wait({waiting})
        if server.done():
            server.result()
        if server.done() or waiting.result().exit_code != 0:
            tail = await self._lifecycle.exec(self._ref, ["tail", "-c", "2000", log])
            detail = redact(tail.stdout.decode(errors="replace").strip(), 400)
            raise self._settings.application_error(f"the application did not start: {detail}")
        deadline = time.monotonic() + limit
        async with self._http() as client:
            while time.monotonic() < deadline:
                try:
                    if (await client.get(f"{self.base_url}/health")).status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
        raise self._settings.infrastructure_error(
            f"the application runs but {self.base_url} does not answer, check the service grant"
        )

    async def _kill(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        try:
            gone = await self._lifecycle.kill_marked(self._ref, self._marker)
            await asyncio.wait({server}, timeout=15)
        finally:
            server.cancel()
        if not gone:
            raise self._settings.infrastructure_error("the application could not be killed")

    async def _helper(self, argv: list[str], what: str) -> bytes:
        done = await self._lifecycle.exec(
            self._ref, argv, timeout_s=30, max_output_bytes=MAX_DATABASE
        )
        if done.exit_code != 0 or done.truncated:
            detail = redact(done.stderr.decode(errors="replace").strip(), 300)
            raise self._settings.infrastructure_error(f"could not {what}: {detail}")
        return done.stdout

    def _parse(self, packed: bytes) -> StoreState:
        with tempfile.TemporaryDirectory(prefix="forkcast-store-") as scratch:
            with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
                for member in tar:
                    source = tar.extractfile(member) if member.isreg() else None
                    if source is None or not member.name.startswith("lastdrop.db"):
                        raise self._settings.infrastructure_error("the copy holds a strange entry")
                    Path(scratch, Path(member.name).name).write_bytes(source.read())
            return self._read_store(Path(scratch, "lastdrop.db"), self._stock)

    def _env(self) -> dict[str, str]:
        return {
            "LASTDROP_DB": f"{self._trial}/lastdrop.db",
            "LASTDROP_AUTHORISER_URL": self._authoriser_url,
            "LASTDROP_AUTHORISER_TIMEOUT_MS": "2000",
            "PYTHONDONTWRITEBYTECODE": "1",
        }


def service_url(service: str, sprite: str) -> str:
    """The documented address of an HTTP service on another Sprite. It only works with a grant."""
    return f"http://{service}--{sprite}.sprite.internal"


def hub_service_url(
    hub: str = "forkcast-hub", *, port: int = 9100, service: str = "authoriser"
) -> Callable[[SandboxRef, int], Awaitable[str]]:
    """Gives the evaluator the address at which a fork can reach its authoriser."""

    async def address(_: SandboxRef, listening: int) -> str:
        if listening != port:
            raise LifecycleError(f"the authoriser has to listen on {port}, not {listening}")
        return service_url(service, hub)

    return address
