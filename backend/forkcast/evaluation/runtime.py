from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from pydantic import ValidationError

from ..contracts.models import ExecutionMode, SandboxRef, StoreOrder, StoreState
from .assets import APP_SUBDIR, Fixture, HarnessAssets
from .errors import ApplicationStartError, InfrastructureError, StoreContractError
from .tree import UnsafeTreeError, tree_digest

START_TIMEOUT_S = 20
LOG_TAIL_BYTES = 2_000
READY_LINE = b"Application startup complete"
BOUND_LINE = b"Uvicorn running on"


def read_store(path: Path, fixture: Fixture, initial_stock: int) -> StoreState:
    """Reads the shop's tables without going through the application. Charges stay empty."""
    for attempt in range(20):
        try:
            return _read_store(path, fixture, initial_stock)
        except sqlite3.OperationalError as exc:
            if "no such" in str(exc):
                raise StoreContractError(str(exc)) from exc
            time.sleep(0.02 * (attempt + 1))
    # After a crash a journal may need a rollback, which a read-only connection cannot do.
    with tempfile.TemporaryDirectory(prefix="forkcast-read-") as scratch:
        for suffix in ("", "-journal", "-wal"):
            part = path.with_name(path.name + suffix)
            if part.exists():
                shutil.copyfile(part, Path(scratch, path.name + suffix))
        try:
            return _read_store(Path(scratch, path.name), fixture, initial_stock, mode="rw")
        except sqlite3.Error as exc:
            raise StoreContractError(f"the database cannot be read: {exc}") from exc


def _read_store(path: Path, fixture: Fixture, initial_stock: int, mode: str = "ro") -> StoreState:
    conn = sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True, timeout=2)
    try:
        conn.execute("BEGIN")
        for table, columns in fixture.tables.items():
            conn.execute(f"SELECT {', '.join(columns)} FROM {table} LIMIT 0")  # noqa: S608
        items = conn.execute("SELECT item_id, stock FROM items").fetchall()
        orders = conn.execute(
            "SELECT order_id, request_id, buyer_id, quantity, status FROM orders ORDER BY rowid"
        ).fetchall()
    finally:
        conn.close()
    stock = dict(items).get(fixture.item_id)
    if len(items) != 1 or not isinstance(stock, int):
        raise StoreContractError("the items table no longer holds exactly the one seeded item")
    try:
        rows = [
            StoreOrder(order_id=o, request_id=r, buyer_id=b, quantity=q, status=s)
            for o, r, b, q, s in orders
        ]
    except ValidationError as exc:
        raise StoreContractError("an order holds values of the wrong type") from exc
    return StoreState(initial_stock=initial_stock, stock=stock, orders=rows, charges=[])


def verify_clean_store(path: Path, fixture: Fixture, stock: int) -> None:
    """A patch may extend the schema, but the seeded rows have to be the approved ones."""
    try:
        state = read_store(path, fixture, stock)
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT item_id, name, price_cents FROM items").fetchone()
        finally:
            conn.close()
    except (StoreContractError, sqlite3.Error) as exc:
        raise ApplicationStartError(f"the initial database is not usable: {exc}") from exc
    expected = (fixture.item_id, fixture.name, fixture.price_cents)
    if row != expected or state.stock != stock or state.orders:
        raise ApplicationStartError("the initial database does not match the approved fixture")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LocalRuntime:
    """Real uvicorn processes in a directory on this machine. No isolation is claimed."""

    mode = ExecutionMode.LOCAL

    def __init__(self, app_dir: Path, authoriser_url: str, fixture: Fixture) -> None:
        self._app_dir = app_dir
        self._authoriser_url = authoriser_url
        self._fixture = fixture
        self._scratch = Path(tempfile.mkdtemp(prefix="forkcast-run-"))
        self._process: subprocess.Popen[bytes] | None = None
        self._db = self._scratch / "trial" / "lastdrop.db"
        self._log = self._scratch / "server.log"
        self._initial_stock = 0
        self._workers = 1
        self._port = 0
        self.base_url = ""
        self.source_tree_sha256 = self._digest()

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
        shutil.copyfile(clean, self._db)
        self._initial_stock, self._workers = initial_stock, server_workers
        self._port = _free_port()
        self.base_url = f"http://127.0.0.1:{self._port}"
        await self._launch()

    def _clean_store(self, stock: int) -> Path:
        path = self._scratch / f"clean-{stock}" / "lastdrop.db"
        if path.exists():
            return path
        path.parent.mkdir()
        try:
            done = subprocess.run(  # noqa: S603
                [self._python(), "-m", "app.initdb", "--stock", str(stock)],
                cwd=self._app_dir,
                env=self._env(path),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=START_TIMEOUT_S,
                check=False,
            )
            if done.returncode != 0 or not path.exists():
                tail = done.stdout[-LOG_TAIL_BYTES:].decode(errors="replace").strip()
                raise ApplicationStartError(f"initdb failed: {tail[-400:]}")
            verify_clean_store(path, self._fixture, stock)
            _fold_wal(path)
        except subprocess.TimeoutExpired as exc:
            shutil.rmtree(path.parent)
            raise ApplicationStartError("initdb did not finish") from exc
        except ApplicationStartError:
            shutil.rmtree(path.parent)
            raise
        except OSError as exc:
            raise InfrastructureError(f"initdb could not be run: {exc}") from exc
        return path

    async def _launch(self) -> None:
        argv = [self._python(), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1"]
        argv += ["--port", str(self._port), "--workers", str(self._workers), "--no-access-log"]
        try:
            with self._log.open("wb") as log:
                self._process = subprocess.Popen(  # noqa: ASYNC220, S603
                    argv,
                    cwd=self._app_dir,
                    env=self._env(self._db),
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
        except OSError as exc:
            raise InfrastructureError(f"the application could not be launched: {exc}") from exc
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
                    if "address already in use" in tail.lower():
                        raise InfrastructureError("the chosen port was taken")
                    raise ApplicationStartError(f"the application exited at start: {tail[-400:]}")
                # Every worker has to be up, or a two-process case would quietly run on one. The
                # port has to be ours, or another application there would answer the health check.
                log = self._log.read_bytes()
                if BOUND_LINE in log and log.count(READY_LINE) >= self._workers:
                    with contextlib.suppress(httpx.HTTPError):
                        if (await client.get("/health")).status_code == 200:
                            return
                await asyncio.sleep(0.02)
        raise ApplicationStartError(
            f"the application was not healthy after {START_TIMEOUT_S} s: {self.log_tail()[-300:]}"
        )

    def log_tail(self) -> str:
        if not self._log.exists():
            return ""
        with self._log.open("rb") as log:
            log.seek(max(0, self._log.stat().st_size - LOG_TAIL_BYTES))
            return log.read().decode(errors="replace").strip()

    async def _kill(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        await asyncio.to_thread(process.wait)

    async def kill_and_restart(self) -> None:
        if self._process is None:
            raise InfrastructureError("the application was not running when it was to be killed")
        await self._kill()
        await self._port_released()
        await self._launch()

    async def _port_released(self) -> None:
        for _ in range(100):
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind(("127.0.0.1", self._port))
                    return
                except OSError:
                    await asyncio.sleep(0.02)
        raise InfrastructureError("the port of the killed application was not released")

    async def read_state(self) -> StoreState:
        return await asyncio.to_thread(read_store, self._db, self._fixture, self._initial_stock)

    async def stop(self) -> None:
        await self._kill()

    async def close(self) -> None:
        await self.stop()
        await asyncio.to_thread(shutil.rmtree, self._scratch, True)


def _fold_wal(path: Path) -> None:
    """Leaves one self-contained file to copy, whichever journal mode the patch chose."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()


class LocalRuntimeFactory:
    def __init__(self, assets: HarnessAssets | None = None) -> None:
        self._fixture = (assets or HarnessAssets()).fixture()

    async def open(self, sandbox: SandboxRef, authoriser_url: str) -> LocalRuntime:
        if sandbox.mode is not ExecutionMode.LOCAL:
            raise InfrastructureError(f"a local runtime cannot open a {sandbox.mode} sandbox")
        return LocalRuntime(_application_dir(sandbox.workdir), authoriser_url, self._fixture)


def _application_dir(workdir: str) -> Path:
    app_dir = Path(workdir).resolve() / APP_SUBDIR
    if not (app_dir / "app").is_dir():
        raise InfrastructureError("the sandbox does not contain demo/lastdrop")
    return app_dir
