from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from ..contracts.models import ExecutionMode, SandboxRef, StoreState
from ..leftovers import new_marker, new_scratch, sweep_scratch
from . import keeper
from .assets import APP_SUBDIR, Fixture, HarnessAssets
from .errors import ApplicationStartError, InfrastructureError
from .store import as_one_file, read_store, verify_clean_store
from .tree import UnsafeTreeError, tree_digest

START_TIMEOUT_S = 20
LOG_TAIL_BYTES = 2_000
MARKER = "LASTFIX_APP"
KEEPER = [sys.executable, "-I", "-S", str(Path(keeper.__file__))]
READY_LINE = b"Application startup complete"
BOUND_LINE = b"Uvicorn running on"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _is_free(port: int) -> bool:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


class LocalRuntime:
    """Real uvicorn processes in a directory on this machine. No isolation is claimed."""

    mode = ExecutionMode.LOCAL

    def __init__(self, app_dir: Path, authoriser_url: str, fixture: Fixture) -> None:
        self._app_dir = app_dir
        self._authoriser_url = authoriser_url
        self._fixture = fixture
        self.source_tree_sha256 = self._digest()
        self._marker = new_marker(MARKER)
        self._scratch = new_scratch(self._marker)
        self._clean: dict[int, bytes] = {}
        self._process: subprocess.Popen[bytes] | None = None
        self._db = self._scratch / "trial" / "lastdrop.db"
        self._log = self._scratch / "server.log"
        self._initial_stock = 0
        self._workers = 1
        self._port = 0
        self.base_url = ""

    def _digest(self) -> str:
        try:
            return tree_digest(self._app_dir)
        except UnsafeTreeError as exc:
            raise ApplicationStartError(str(exc)) from exc

    def _python(self) -> str:
        own = self._app_dir / ".venv" / "bin" / "python"
        return str(own) if own.exists() else sys.executable

    def _env(self, db: Path) -> dict[str, str]:
        return {
            "PATH": os.defpath,
            "HOME": str(self._scratch),
            "LANG": "C.UTF-8",
            MARKER: self._marker.partition("=")[2],
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "LASTDROP_DB": str(db),
            "LASTDROP_AUTHORISER_URL": self._authoriser_url,
            "LASTDROP_AUTHORISER_TIMEOUT_MS": "2000",
        }

    async def start(self, *, initial_stock: int, server_workers: int) -> None:
        await self.stop()
        self.source_tree_sha256 = self._digest()
        clean = await asyncio.to_thread(self._clean_store, initial_stock)
        shutil.rmtree(self._db.parent, ignore_errors=True)
        self._db.parent.mkdir()
        self._db.write_bytes(clean)
        self._initial_stock, self._workers = initial_stock, server_workers
        self._port = _free_port()
        self.base_url = f"http://127.0.0.1:{self._port}"
        await self._launch()

    def _clean_store(self, stock: int) -> bytes:
        """Made once. It is kept in memory, because the shop can write to every folder here."""
        if stock not in self._clean:
            self._clean[stock] = self._seed(stock)
        return self._clean[stock]

    def _seed(self, stock: int) -> bytes:
        folder = self._scratch / f"clean-{stock}"
        folder.mkdir()
        path, log = folder / "lastdrop.db", folder / "initdb.log"
        process = self._spawn(["-m", "app.initdb", "--stock", str(stock)], path, log)
        try:
            code = process.wait(timeout=START_TIMEOUT_S)
            if code != 0 or not path.exists():
                raise ApplicationStartError(f"initdb failed: {_tail(log)[-400:]}")
            verify_clean_store(path, self._fixture, stock)
            return as_one_file(path)
        except subprocess.TimeoutExpired as exc:
            raise ApplicationStartError("initdb did not finish") from exc
        finally:
            self._end(process)
            shutil.rmtree(folder, ignore_errors=True)

    def _spawn(self, arguments: list[str], db: Path, log: Path) -> subprocess.Popen[bytes]:
        """The keeper holds on to whatever the shop starts, and ends it if we are killed."""
        argv = [*KEEPER, "run", str(log), str(self._scratch), self._python(), *arguments]
        try:
            return subprocess.Popen(  # noqa: S603
                argv,
                cwd=self._app_dir,
                env=self._env(db),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as exc:
            raise InfrastructureError(f"the application could not be launched: {exc}") from exc

    def _end(self, process: subprocess.Popen[bytes]) -> None:
        gone = keeper.end(self._marker)
        if process.stdin is not None:
            with contextlib.suppress(OSError):
                process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            gone = False
        if not gone:
            raise InfrastructureError("some processes of the application could not be ended")

    async def _launch(self) -> None:
        argv = ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self._port)]
        argv += ["--workers", str(self._workers), "--no-access-log"]
        self._log.unlink(missing_ok=True)
        self._process = self._spawn(argv, self._db, self._log)
        try:
            await self._wait_healthy(self._process)
        except BaseException:
            await self.stop()
            raise

    async def _wait_healthy(self, process: subprocess.Popen[bytes]) -> None:
        deadline = time.monotonic() + START_TIMEOUT_S
        async with httpx.AsyncClient(base_url=self.base_url, timeout=2, trust_env=False) as client:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    tail = self.log_tail()
                    # The words alone prove nothing, because the shop can print them too.
                    if "address already in use" in tail.lower() and not _is_free(self._port):
                        raise InfrastructureError("the chosen port was taken")
                    raise ApplicationStartError(f"the application exited at start: {tail[-400:]}")
                # Every worker has to be up, or a two-process case would quietly run on one. The
                # port has to be ours, or another application there would answer the health check.
                log = self._log.read_bytes() if self._log.exists() else b""
                if BOUND_LINE in log and log.count(READY_LINE) >= self._workers:
                    with contextlib.suppress(httpx.HTTPError):
                        if (await client.get("/health")).status_code == 200:
                            return
                await asyncio.sleep(0.02)
        raise ApplicationStartError(
            f"the application was not healthy after {START_TIMEOUT_S} s: {self.log_tail()[-300:]}"
        )

    def log_tail(self) -> str:
        return _tail(self._log)

    async def _kill(self) -> None:
        process, self._process = self._process, None
        if process is not None:
            await asyncio.to_thread(self._end, process)

    async def check_route(self) -> None:
        """Nothing stands between the evaluator and a process on this machine."""

    async def kill_and_restart(self) -> None:
        if self._process is None:
            raise InfrastructureError("the application was not running when it was to be killed")
        await self._kill()
        await self._port_released()
        await self._launch()

    async def _port_released(self) -> None:
        for _ in range(100):
            if _is_free(self._port):
                return
            await asyncio.sleep(0.02)
        raise InfrastructureError("the port of the killed application was not released")

    async def read_state(self) -> StoreState:
        return await asyncio.to_thread(read_store, self._db, self._fixture, self._initial_stock)

    async def stop(self) -> None:
        await self._kill()

    async def close(self) -> None:
        try:
            await self.stop()
        finally:
            await asyncio.to_thread(shutil.rmtree, self._scratch, True)


def _tail(path: Path) -> str:
    if not path.exists():
        return ""
    with path.open("rb") as log:
        log.seek(max(0, path.stat().st_size - LOG_TAIL_BYTES))
        return log.read().decode(errors="replace").strip()


class LocalRuntimeFactory:
    def __init__(self, assets: HarnessAssets | None = None) -> None:
        self._fixture = (assets or HarnessAssets()).fixture()
        sweep_scratch()

    async def open(self, sandbox: SandboxRef, authoriser_url: str) -> LocalRuntime:
        if sandbox.mode is not ExecutionMode.LOCAL:
            raise InfrastructureError(f"a local runtime cannot open a {sandbox.mode} sandbox")
        return LocalRuntime(_application_dir(sandbox.workdir), authoriser_url, self._fixture)


def _application_dir(workdir: str) -> Path:
    app_dir = Path(workdir).resolve() / APP_SUBDIR
    if not (app_dir / "app").is_dir():
        raise InfrastructureError("the sandbox does not contain demo/lastdrop")
    return app_dir
