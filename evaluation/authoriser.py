"""Stand-in payment authoriser, run by the evaluator outside the application's reach.

Two ports. The public one speaks the application's protocol under /c/<channel>/. The admin one
needs the per-run secret, which arrives on stdin so it never shows up in argv or the environment.
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import os
import secrets
import socket
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

CRASH_GRACE_S = 0.1


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latency_ms: Annotated[int, Field(ge=0, le=1_000)] = 20
    hold_for: Annotated[int, Field(ge=0, le=250)] = 0
    hold_limit_ms: Annotated[int, Field(ge=0, le=10_000)] = 500
    decline_first: Annotated[int, Field(ge=0, le=50)] = 0
    error_first: Annotated[int, Field(ge=0, le=50)] = 0
    crash: bool = False


class AuthoriseBody(BaseModel):
    request_id: Annotated[str, Field(min_length=1, max_length=128)]
    amount_cents: Annotated[int, Field(ge=0)]


class VoidBody(BaseModel):
    charge_id: Annotated[str, Field(min_length=1, max_length=128)]


@dataclass
class Charge:
    charge_id: str
    request_id: str
    amount_cents: int
    captured: bool = True


Fate = Literal["approve", "decline", "error"]


@dataclass
class Channel:
    """The ledger and fault plan for one evaluated application."""

    plan: Plan = field(default_factory=Plan)
    charges: list[Charge] = field(default_factory=list)
    declined: set[str] = field(default_factory=set)
    errors_left: int = 0
    declines_left: int = 0
    arrivals: int = 0
    in_flight: int = 0
    max_in_flight: int = 0
    abandoned: int = 0
    voids: int = 0
    opened_by: str | None = None
    armed: bool = False
    epoch: int = 0
    last_activity: float = field(default_factory=time.monotonic)
    gate: asyncio.Event = field(default_factory=asyncio.Event)
    held: asyncio.Event = field(default_factory=asyncio.Event)
    timer: asyncio.TimerHandle | None = None

    def __post_init__(self) -> None:
        self.errors_left = self.plan.error_first
        self.declines_left = self.plan.decline_first
        if self.plan.hold_for == 0 and not self.plan.crash:
            self.gate.set()

    def close(self) -> None:
        if self.timer:
            self.timer.cancel()
        self.held.set()
        self.gate.set()

    def open(self, reason: str) -> None:
        if not self.gate.is_set():
            self.opened_by = reason
            self.gate.set()

    def _threshold(self, reason: str) -> None:
        if self.plan.crash:
            if self.in_flight:
                self.held.set()
            return
        self.held.set()
        self.open(reason)

    def arrive(self) -> None:
        self.arrivals += 1
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.last_activity = time.monotonic()
        if self.gate.is_set():
            return
        if self.in_flight >= max(1, self.plan.hold_for):
            self._threshold("count")
        elif self.timer is None:
            loop = asyncio.get_running_loop()
            self.timer = loop.call_later(self.plan.hold_limit_ms / 1000, self._threshold, "time")

    def leave(self, *, abandoned: bool) -> None:
        self.in_flight -= 1
        self.last_activity = time.monotonic()
        if abandoned:
            self.abandoned += 1
            if self.armed and not self.gate.is_set():
                asyncio.get_running_loop().call_later(CRASH_GRACE_S, self.open, "crash")

    def fate(self, request_id: str) -> Fate:
        if request_id in self.declined:
            return "decline"
        if self.errors_left:
            self.errors_left -= 1
            return "error"
        if self.declines_left and self.live_charge(request_id) is None:
            self.declines_left -= 1
            self.declined.add(request_id)
            return "decline"
        return "approve"

    def live_charge(self, request_id: str) -> Charge | None:
        return next((c for c in self.charges if c.request_id == request_id and c.captured), None)

    def capture(self, body: AuthoriseBody) -> Charge:
        charge = self.live_charge(body.request_id)
        if charge is None:
            charge = Charge(f"ch_{secrets.token_hex(8)}", body.request_id, body.amount_cents)
            self.charges.append(charge)
        return charge

    def void(self, charge_id: str) -> bool:
        self.last_activity = time.monotonic()
        for charge in self.charges:
            if charge.charge_id == charge_id:
                self.voids += charge.captured
                charge.captured = False
                return True
        return False

    def snapshot(self) -> dict[str, Any]:
        return {
            "charges": [vars(c) for c in self.charges],
            "arrivals": self.arrivals,
            "in_flight": self.in_flight,
            "max_in_flight": self.max_in_flight,
            "abandoned": self.abandoned,
            "voids": self.voids,
            "opened_by": self.opened_by,
            "idle_ms": int((time.monotonic() - self.last_activity) * 1000),
        }


async def _hung_up(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _wait_or_hang_up(request: Request, waits: Callable[[], Awaitable[object]]) -> bool:
    """True when the wait finished, False when the caller went away first."""
    gone = asyncio.ensure_future(_hung_up(request))
    done = asyncio.ensure_future(waits())
    try:
        await asyncio.wait({gone, done}, return_when=asyncio.FIRST_COMPLETED)
        return not gone.done()
    finally:
        gone.cancel()
        done.cancel()


def build_apps(secret: str) -> tuple[FastAPI, FastAPI]:
    channels: dict[str, Channel] = {}
    public = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    admin = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def find(token: str) -> Channel:
        channel = channels.get(token)
        if channel is None:
            raise HTTPException(404)
        return channel

    @public.post("/c/{token}/authorise")
    async def authorise(token: str, body: AuthoriseBody, request: Request) -> Response:
        channel = find(token)
        fate = channel.fate(body.request_id)
        epoch = channel.epoch
        channel.arrive()
        answered = False
        try:
            # A caller that hangs up before the decision was never answered, so nothing is captured.
            waited = await _wait_or_hang_up(request, channel.gate.wait)
            if not waited or channel.epoch != epoch:
                return Response(status_code=499)
            latency_s = channel.plan.latency_ms / 1000
            if not await _wait_or_hang_up(request, lambda: asyncio.sleep(latency_s)):
                return Response(status_code=499)
            answered = True
            if fate == "error":
                return JSONResponse({"error": "unavailable"}, status_code=503)
            if fate == "decline":
                return JSONResponse({"error": "declined"}, status_code=402)
            charge = channel.capture(body)
            return JSONResponse({"charge_id": charge.charge_id, "status": "captured"})
        finally:
            channel.leave(abandoned=not answered)

    @public.post("/c/{token}/void")
    async def void(token: str, body: VoidBody) -> Response:
        if not find(token).void(body.charge_id):
            return JSONResponse({"error": "unknown_charge"}, status_code=404)
        return JSONResponse({"charge_id": body.charge_id, "status": "voided"})

    def authorised(x_admin_secret: Annotated[str, Header()] = "") -> None:
        if not hmac.compare_digest(x_admin_secret.encode(), secret.encode()):
            raise HTTPException(404)

    guard = [Depends(authorised)]

    @admin.get("/ready", dependencies=guard)
    async def ready() -> dict[str, bool]:
        return {"ready": True}

    @admin.post("/channels", dependencies=guard)
    async def create() -> dict[str, str]:
        token = secrets.token_urlsafe(18)
        channels[token] = Channel()
        return {"channel": token}

    @admin.delete("/channels/{token}", dependencies=guard)
    async def delete(token: str) -> None:
        find(token).close()
        del channels[token]

    @admin.put("/channels/{token}/plan", dependencies=guard)
    async def configure(token: str, plan: Plan) -> None:
        find(token).close()
        channels[token] = Channel(plan)

    @admin.get("/channels/{token}", dependencies=guard)
    async def state(token: str) -> dict[str, Any]:
        return find(token).snapshot()

    @admin.post("/channels/{token}/wait-held", dependencies=guard)
    async def wait_held(token: str, timeout_ms: int = 2_000) -> dict[str, bool]:
        channel = find(token)
        try:
            await asyncio.wait_for(channel.held.wait(), min(timeout_ms, 10_000) / 1000)
        except TimeoutError:
            return {"held": False}
        return {"held": channel.in_flight > 0}

    @admin.post("/channels/{token}/arm-crash", dependencies=guard)
    async def arm(token: str) -> None:
        find(token).armed = True

    @admin.post("/channels/{token}/finish-crash", dependencies=guard)
    async def finish_crash(token: str) -> None:
        """For links that hide a hang-up: drops what the dead process was waiting for."""
        channel = find(token)
        if not channel.gate.is_set():
            channel.epoch += 1
            channel.open("harness")

    @admin.post("/channels/{token}/clear-faults", dependencies=guard)
    async def clear(token: str) -> None:
        channel = find(token)
        channel.open("harness")
        channel.errors_left = channel.declines_left = 0

    return public, admin


async def serve(host: str, port: int, admin_port: int, secret: str) -> None:
    public, admin = build_apps(secret)
    servers, sockets = [], []
    for app, bind_host, bind_port in ((public, host, port), (admin, "127.0.0.1", admin_port)):
        sock = socket.create_server((bind_host, bind_port), backlog=512)
        config = uvicorn.Config(app, log_level="error", timeout_keep_alive=75, lifespan="off")
        servers.append(uvicorn.Server(config))
        sockets.append(sock)
    print(*(sock.getsockname()[1] for sock in sockets), flush=True)

    # The parent keeps our stdin open, so its death takes this process with it.
    asyncio.get_running_loop().add_reader(sys.stdin.fileno(), lambda: os._exit(0))
    await asyncio.gather(
        *(server.serve(sockets=[sock]) for server, sock in zip(servers, sockets, strict=True))
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--admin-port", type=int, default=0)
    args = parser.parse_args()
    stdin = open(0, "rb", buffering=0, closefd=False)  # noqa: SIM115
    run_secret = stdin.readline().decode().strip()
    if len(run_secret) < 32:
        sys.exit("expected a secret of at least 32 characters on stdin")
    asyncio.run(serve(args.host, args.port, args.admin_port, run_secret))
