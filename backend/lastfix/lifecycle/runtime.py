from __future__ import annotations

import asyncio
import io
import secrets
import tarfile
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import httpx

from ..contracts.interfaces import ExecResult, LifecycleError
from ..contracts.models import ExecutionMode, SandboxRef, StoreState
from ..evaluation.assets import HarnessAssets
from ..evaluation.errors import (
    ApplicationStartError,
    ForeignAnswerError,
    InfrastructureError,
)
from ..evaluation.store import read_store, verify_clean_store
from ..evaluation.trial import direct_client
from ..security.redact import redact
from . import trialkit
from .names import HUB
from .network import AUTHORISER_PORT, Pace, app_service, authoriser_url, service_url
from .sprites import KEEPER, SpritesLifecycle
from .template import SUBTREE, source_digest

APP_MARKER = "LASTFIX_APP"
MAX_DATABASE = 5_000_000
SIGNATURE = "x-lastfix-trial"
# As many buyers as a case may have, WorkloadCase in the contracts.
ROUTE_WIDTH = 50
# The check before a trial, then as many requests as a case may send and a few questions.
TRIAL_CONNECTIONS = 2 * ROUTE_WIDTH + 20
ROUTE_TRIES = 4
SUFFIXES = trialkit.SUFFIXES
_FILES = {f"lastdrop.db{suffix}" for suffix in SUFFIXES}
_KIT = Path(trialkit.__file__).read_text()


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    lanes: int = 1
    # The service proxy may not reach a loopback listener. Grants decide who can connect.
    bind_host: str = "0.0.0.0"  # noqa: S104
    # The Sprite's own interpreter. The application's could have been changed by the patch.
    python: str = "python3"
    start_timeout_s: float = 30.0
    lifetime_s: float = 570.0
    service: Callable[[int], tuple[str, int]] = app_service
    application_error: type[Exception] = ApplicationStartError
    infrastructure_error: type[Exception] = InfrastructureError


StoreReader = Callable[[Path, int], StoreState]
TreeDigest = Callable[[SandboxRef], Awaitable[str]]
HttpFactory = Callable[[str], httpx.AsyncClient]


class SpritesRuntimeFactory:
    """Runs the patched application in its evaluation fork. Not yet exercised on Fly.io.

    The charges stay with the evaluator, which owns the authoriser's ledger.
    """

    def __init__(
        self,
        lifecycle: SpritesLifecycle,
        *,
        assets: HarnessAssets | None = None,
        read_store: StoreReader | None = None,
        tree_digest: TreeDigest | None = None,
        settings: RuntimeSettings | None = None,
        http: HttpFactory | None = None,
    ) -> None:
        self.lifecycle = lifecycle
        self.settings = settings or RuntimeSettings()
        self.fixture = (assets or HarnessAssets()).fixture()
        self.read_store = read_store or self._read
        self.tree_digest = tree_digest or partial(
            source_digest, lifecycle, python=self.settings.python
        )
        self.http = http or direct_client
        self.pace = Pace()
        self._busy: set[tuple[str, int]] = set()

    def _read(self, path: Path, stock: int) -> StoreState:
        return read_store(path, self.fixture, stock)

    async def open(self, sandbox: SandboxRef, authoriser_url: str) -> SpritesRuntime:
        """`authoriser_url` has to be an address the fork can reach, see `hub_service_url`."""
        if sandbox.mode is not ExecutionMode.SPRITES:
            raise self.settings.infrastructure_error("this runtime only opens Sprites")
        digest = await self.tree_digest(sandbox)
        lanes = range(self.settings.lanes)
        lane = next((n for n in lanes if (sandbox.name, n) not in self._busy), None)
        if lane is None:
            raise self.settings.infrastructure_error(
                f"all {len(lanes)} lanes of {sandbox.name} are in use"
            )
        self._busy.add((sandbox.name, lane))
        return SpritesRuntime(self, sandbox, authoriser_url, digest, lane)

    def release(self, sandbox: SandboxRef, lane: int) -> None:
        self._busy.discard((sandbox.name, lane))


class SpritesRuntime:
    mode = ExecutionMode.SPRITES

    def __init__(
        self,
        owner: SpritesRuntimeFactory,
        sandbox: SandboxRef,
        authoriser_url: str,
        source_tree_sha256: str,
        lane: int,
    ) -> None:
        self._owner = owner
        self._lifecycle = owner.lifecycle
        self._settings = owner.settings
        self._ref = sandbox
        self._authoriser_url = authoriser_url
        self._lane = lane
        service, self._port = self._settings.service(lane)
        self._app = f"{sandbox.workdir}/{SUBTREE}"
        self._python = f"{self._app}/.venv/bin/python"
        self._folder = f"{sandbox.workdir.rsplit('/', 1)[0]}/trials/{secrets.token_hex(6)}"
        self._database = ""
        self._stock = 0
        self._workers = 1
        self._marker = ""
        self._server: asyncio.Task[ExecResult] | None = None
        self.source_tree_sha256 = source_tree_sha256
        self.base_url = service_url(service, sandbox.name, self._port)
        self._signature = secrets.token_hex(16)

    async def start(self, *, initial_stock: int, server_workers: int) -> None:
        await self.stop()
        self._stock, self._workers = initial_stock, server_workers
        clean = f"{self._folder}/clean-{initial_stock}/lastdrop.db"
        self._database = f"{self._folder}/{secrets.token_hex(6)}/lastdrop.db"
        prepared, self.source_tree_sha256 = await asyncio.gather(
            self._kit("prepare", clean, self._database, self._python, str(initial_stock), KEEPER),
            self._owner.tree_digest(self._ref),
        )
        if prepared.exit_code == 3:
            tail = redact(prepared.stderr.decode(errors="replace").strip(), 400)
            raise self._settings.application_error(f"the shop could not be seeded: {tail}")
        packed = self._checked(prepared, "prepare the store")
        try:
            await asyncio.to_thread(self._verify, packed)
        except ApplicationStartError as error:
            raise self._settings.application_error(str(error)) from error
        await self._owner.pace.room(TRIAL_CONNECTIONS)
        await self._launch()
        await self._open_route()

    async def _open_route(self) -> None:
        """Nothing has been asked of the shop yet, so trying again here hides nothing it did."""
        for left in reversed(range(ROUTE_TRIES)):
            try:
                await asyncio.gather(self._check_way_in(), self._check_way_out())
                return
            except self._settings.infrastructure_error:
                if not left:
                    raise
            self._owner.pace.empty()
            await self._owner.pace.room(TRIAL_CONNECTIONS)

    def client(self) -> httpx.AsyncClient:
        """Takes only answers that carry this application's signature, whatever their status."""
        client = self._owner.http(self.base_url)
        client.event_hooks = {"request": [self._count], "response": [self._require_signature]}
        return client

    async def _count(self, _: httpx.Request) -> None:
        self._owner.pace.spend(1)

    async def _require_signature(self, reply: httpx.Response) -> None:
        if reply.headers.get(SIGNATURE) != self._signature:
            raise ForeignAnswerError(
                f"{self.base_url} gave {reply.status_code}, which is not the application's answer"
            )

    async def check_route(self) -> None:
        if self._server is None or self._server.done():
            return  # The application itself is gone, so a lost connection is its own doing.
        await asyncio.gather(self._check_way_in(), self._check_way_out())

    async def _check_way_in(self) -> None:
        """Holds many requests open at once. Each lacks every field, so none can buy anything."""
        open_now, all_open = 0, asyncio.Event()

        async def body() -> AsyncIterator[bytes]:
            nonlocal open_now
            open_now += 1
            if open_now == ROUTE_WIDTH:
                all_open.set()
            yield b"{"
            await all_open.wait()
            yield b"}"

        async def ask(client: httpx.AsyncClient) -> bool:
            headers = {"content-type": "application/json"}
            try:
                async with asyncio.timeout(10):
                    await client.post("/purchase", content=body(), headers=headers, timeout=10)
            except (httpx.HTTPError, ForeignAnswerError, TimeoutError):
                all_open.set()
                return False
            return True

        async with self.client() as client:
            answered = sum(await asyncio.gather(*(ask(client) for _ in range(ROUTE_WIDTH))))
        if answered < ROUTE_WIDTH:
            raise self._settings.infrastructure_error(
                f"only {answered} of {ROUTE_WIDTH} requests at once reached the application on "
                f"{self._ref.name}, so its workload cannot be delivered"
            )

    async def _check_way_out(self) -> None:
        done = await self._kit("reach", self._authoriser_url, str(ROUTE_WIDTH))
        self._checked(done, "reach the authoriser as often as a case may")

    async def kill_and_restart(self) -> None:
        if self._server is None or self._server.done():
            raise self._settings.infrastructure_error(
                f"the application on {self._ref.name} was not running"
            )
        await self._kill()
        await self._launch()

    async def read_state(self) -> StoreState:
        """Read from the database files, not from the application's account of them."""
        packed = self._checked(await self._kit("copy", self._database), "copy the store")
        return await asyncio.to_thread(self._parse, packed)

    async def stop(self) -> None:
        if self._server is not None:
            await self._kill()

    async def close(self) -> None:
        try:
            await self.stop()
        finally:
            self._owner.release(self._ref, self._lane)

    async def _launch(self) -> None:
        self._marker = f"{APP_MARKER}={secrets.token_hex(12)}"
        key, value = self._marker.split("=")
        log = f"{self._database.rsplit('/', 1)[0]}/{value}.log"
        argv = [self._python, "-m", "uvicorn", "app.main:app", "--host", self._settings.bind_host]
        argv += ["--port", str(self._port), "--workers", str(self._workers), "--no-access-log"]
        argv += ["--header", f"{SIGNATURE}:{self._signature}"]
        # The open exec also keeps the Sprite awake for as long as the trial runs.
        self._server = asyncio.create_task(
            self._lifecycle.exec(
                self._ref,
                [self._settings.python, "-I", "-c", KEEPER, "run", log, "", *argv],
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
        arguments = (log, str(self._workers), str(self._port), self._marker, str(limit))
        waiting = asyncio.create_task(self._kit("ready", *arguments, timeout_s=limit + 10))
        try:
            await asyncio.wait({waiting, server}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            if not waiting.done():
                waiting.cancel()
                await asyncio.wait({waiting})
        if server.done():
            server.result()
        code = 0 if waiting.cancelled() else waiting.result().exit_code
        tail = b""
        if server.done() or code != 0:
            tail = (await self._lifecycle.exec(self._ref, ["tail", "-c", "2000", log])).stdout
        # The shop can print these words too, so they count only while somebody holds the port.
        if server.done() and b"address already in use" in tail.lower():
            code = (await self._kit("taken", str(self._port))).exit_code
        if code == 5:
            raise self._settings.infrastructure_error(
                f"another program holds port {self._port} on {self._ref.name}"
            )
        if code == 6:
            raise self._settings.infrastructure_error(
                f"the application's port on {self._ref.name} cannot be checked"
            )
        if server.done() or code != 0:
            detail = redact(tail.decode(errors="replace").strip(), 400)
            raise self._settings.application_error(f"the application did not start: {detail}")
        await self._reach(limit)

    async def _reach(self, limit: float) -> None:
        deadline = time.monotonic() + limit
        async with self.client() as client:
            while time.monotonic() < deadline:
                try:
                    if (await client.get("/health", timeout=5)).status_code == 200:
                        return
                except (httpx.HTTPError, ForeignAnswerError):
                    pass
                await asyncio.sleep(0.2)
        raise self._settings.infrastructure_error(
            f"the application runs on {self._ref.name} but {self.base_url} does not answer the "
            "hub. Its service or the grant is missing, `doctor --live` tells which"
        )

    async def _kill(self) -> None:
        server, self._server = self._server, None
        if server is None:
            return
        try:
            python = self._settings.python
            gone = await self._lifecycle.end_family(self._ref, self._marker, python)
            await asyncio.wait({server}, timeout=15)
        finally:
            server.cancel()
        if not gone:
            raise self._settings.infrastructure_error(
                f"the application on {self._ref.name} could not be killed"
            )

    async def _kit(self, *arguments: str, timeout_s: float = 45) -> ExecResult:
        return await self._lifecycle.exec(
            self._ref,
            [self._settings.python, "-I", "-c", _KIT, *arguments],
            cwd=self._app,
            env=self._env(),
            timeout_s=timeout_s,
            max_output_bytes=MAX_DATABASE,
        )

    def _checked(self, done: ExecResult, what: str) -> bytes:
        if done.exit_code != 0 or done.truncated:
            detail = redact(done.stderr.decode(errors="replace").strip(), 300)
            text = f"could not {what} on {self._ref.name} (exit {done.exit_code}): {detail}"
            raise self._settings.infrastructure_error(text)
        return done.stdout

    def _verify(self, packed: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix="lastfix-store-") as scratch:
            verify_clean_store(self._unpack(packed, scratch), self._owner.fixture, self._stock)

    def _parse(self, packed: bytes) -> StoreState:
        with tempfile.TemporaryDirectory(prefix="lastfix-store-") as scratch:
            return self._owner.read_store(self._unpack(packed, scratch), self._stock)

    def _unpack(self, packed: bytes, scratch: str) -> Path:
        with tarfile.open(fileobj=io.BytesIO(packed)) as tar:
            for number, member in enumerate(tar):
                # A sparse entry can be a few bytes here and any size once it is unpacked.
                plain = member.isreg() and not member.issparse() and member.size <= MAX_DATABASE
                source = tar.extractfile(member) if plain and number < len(SUFFIXES) else None
                if source is None or member.name not in _FILES:
                    raise self._settings.infrastructure_error("the copy holds a strange entry")
                Path(scratch, Path(member.name).name).write_bytes(source.read())
        return Path(scratch, "lastdrop.db")

    def _env(self) -> dict[str, str]:
        return {
            "LASTDROP_DB": self._database,
            "LASTDROP_AUTHORISER_URL": self._authoriser_url,
            "LASTDROP_AUTHORISER_TIMEOUT_MS": "2000",
            "PYTHONDONTWRITEBYTECODE": "1",
        }


def hub_service_url(
    hub: str = HUB, *, port: int = AUTHORISER_PORT
) -> Callable[[SandboxRef, int], Awaitable[str]]:
    """Gives the evaluator the address at which a fork can reach its authoriser."""

    async def address(_: SandboxRef, listening: int) -> str:
        if listening != port:
            raise LifecycleError(f"the authoriser has to listen on {port}, not {listening}")
        return authoriser_url(hub)

    return address
