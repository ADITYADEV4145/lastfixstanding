from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from ..contracts.models import SandboxRef, ScenarioParams, StoreCharge
from .assets import HarnessAssets
from .errors import InfrastructureError
from .workload import HarnessTiming


@dataclass(frozen=True, slots=True)
class Ledger:
    charges: list[StoreCharge]
    arrivals: int
    in_flight: int
    max_in_flight: int
    abandoned: int
    voids: int
    refused: int
    opened_by: str | None
    idle_ms: int


class AuthoriserChannel(Protocol):
    """One application's private ledger, as the evaluator controls it."""

    app_url: str

    async def configure(self, params: ScenarioParams, timing: HarnessTiming) -> None: ...

    async def ledger(self) -> Ledger: ...

    async def wait_held(self, timeout_ms: int) -> bool: ...

    async def arm_crash(self) -> None: ...

    async def finish_crash(self) -> None: ...

    async def clear_faults(self) -> None: ...


class AuthoriserProvider(Protocol):
    """Where the authoriser runs and which address the sandboxed application can reach it at."""

    def open(self, sandbox: SandboxRef) -> AbstractAsyncContextManager[AuthoriserChannel]: ...

    async def close(self) -> None: ...


class HttpAuthoriserChannel:
    def __init__(self, admin: httpx.AsyncClient, token: str, public_url: str) -> None:
        self._admin = admin
        self._path = f"/channels/{token}"
        self.app_url = f"{public_url.rstrip('/')}/c/{token}"

    async def _call(self, method: str, path: str = "", **kwargs: Any) -> httpx.Response:
        try:
            reply = await self._admin.request(method, self._path + path, **kwargs)
            reply.raise_for_status()
        except httpx.HTTPError as exc:
            raise InfrastructureError(f"authoriser control failed: {exc!r}"[:300]) from exc
        return reply

    async def configure(self, params: ScenarioParams, timing: HarnessTiming) -> None:
        plan = {
            "latency_ms": params.auth_latency_ms,
            "hold_for": params.auth_hold_for,
            "hold_limit_ms": timing.hold_limit_ms,
            "decline_first": params.auth_decline_first,
            "error_first": params.auth_error_first,
            "crash": params.restart_during_auth,
        }
        await self._call("PUT", "/plan", json=plan)

    async def ledger(self) -> Ledger:
        raw = (await self._call("GET")).json()
        charges = [
            StoreCharge(
                charge_id=c["charge_id"],
                request_id=c["request_id"],
                amount_cents=c["amount_cents"],
                captured=c["captured"],
            )
            for c in raw.pop("charges")
        ]
        return Ledger(charges=charges, **raw)

    async def wait_held(self, timeout_ms: int) -> bool:
        reply = await self._call("POST", "/wait-held", params={"timeout_ms": timeout_ms})
        return bool(reply.json()["held"])

    async def arm_crash(self) -> None:
        await self._call("POST", "/arm-crash")

    async def finish_crash(self) -> None:
        await self._call("POST", "/finish-crash")

    async def clear_faults(self) -> None:
        await self._call("POST", "/clear-faults")

    async def close(self) -> None:
        with contextlib.suppress(InfrastructureError):
            await self._call("DELETE")


PublicUrl = Callable[[SandboxRef, int], Awaitable[str]]


async def _loopback(sandbox: SandboxRef, port: int) -> str:
    return f"http://127.0.0.1:{port}"


class ProcessAuthoriserProvider:
    """Runs evaluation/authoriser.py as its own process beside the evaluator.

    `public_url` turns the listening port into an address the sandbox can reach. The admin port
    always stays on the evaluator's loopback interface. With `keep_running` one process serves
    every channel until `close`. Without it the process ends with its last channel. It also ends
    when this process does, because it watches its stdin.
    """

    def __init__(
        self,
        assets: HarnessAssets | None = None,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        public_url: PublicUrl = _loopback,
        keep_running: bool = False,
    ) -> None:
        self._assets = assets or HarnessAssets()
        self._host = host
        self._port = port
        self._public_url = public_url
        self._keep_running = keep_running
        self._lock = asyncio.Lock()
        self._users = 0
        self._process: asyncio.subprocess.Process | None = None
        self._admin: httpx.AsyncClient | None = None
        self._public_port = 0

    @contextlib.asynccontextmanager
    async def open(self, sandbox: SandboxRef) -> AsyncIterator[AuthoriserChannel]:
        admin = await self._acquire()
        channel: HttpAuthoriserChannel | None = None
        try:
            public_url = await self._public_url(sandbox, self._public_port)
            try:
                token = (await admin.post("/channels")).raise_for_status().json()["channel"]
            except httpx.HTTPError as exc:
                raise InfrastructureError(f"the authoriser gave no channel: {exc!r}") from exc
            channel = HttpAuthoriserChannel(admin, token, public_url)
            yield channel
        finally:
            if channel is not None:
                await channel.close()
            await self._release()

    async def _acquire(self) -> httpx.AsyncClient:
        async with self._lock:
            if self._process is not None and self._process.returncode is not None:
                await self._end()
            if self._admin is None:
                self._admin = await self._start()
            self._users += 1
            return self._admin

    async def _release(self) -> None:
        async with self._lock:
            self._users -= 1
            if self._users == 0 and not self._keep_running:
                await self._end()

    async def close(self) -> None:
        async with self._lock:
            await self._end()

    async def _end(self) -> None:
        process, admin = self._process, self._admin
        self._process = self._admin = None
        if admin is not None:
            await admin.aclose()
        if process is not None:
            await _stop(process)

    async def _start(self) -> httpx.AsyncClient:
        secret = secrets.token_hex(32)
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(self._assets.authoriser_script),
            *("--host", self._host, "--port", str(self._port)),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={"PATH": os.defpath},
        )
        self._process = process
        if process.stdin is None or process.stdout is None:
            raise InfrastructureError("the authoriser has no pipes")
        process.stdin.write(f"{secret}\n".encode())
        try:
            await process.stdin.drain()
            line = await asyncio.wait_for(process.stdout.readline(), 15)
            self._public_port, admin_port = (int(part) for part in line.split())
        except BaseException as exc:
            await self._end()
            if isinstance(exc, TimeoutError | ValueError | OSError):
                raise InfrastructureError("the authoriser did not start") from exc
            raise
        return httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{admin_port}",
            headers={"x-admin-secret": secret},
            timeout=15,
            trust_env=False,
        )


async def _stop(process: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError):
        process.kill()
    if process.stdin is not None:
        process.stdin.close()
        with contextlib.suppress(OSError):
            await process.stdin.wait_closed()
    await process.wait()
