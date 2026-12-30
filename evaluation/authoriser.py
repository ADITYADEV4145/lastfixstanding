"""Stand-in payment authoriser, run by the evaluator outside the application's reach.

Two ports. The public one speaks the application's protocol under /c/<channel>/. The admin one
needs the per-run secret, which arrives on stdin so it never shows up in argv or the environment.

It runs beside the controller and takes calls from code that nobody trusts, so every request is
judged by its headers first and every connection, body, channel and wait has a limit.
"""

from __future__ import annotations

import argparse
import asyncio
import hmac
import json
import os
import re
import resource
import secrets
import socket
import sys
import time
from collections.abc import Awaitable, Callable, MutableMapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from uvicorn.protocols.http.h11_impl import H11Protocol

CRASH_GRACE_S = 0.1
MAX_BODY = 4_096
MAX_ADMIN_BODY = 65_536
MAX_HEADERS = 8_192
BODY_LIMIT_S = 5.0
HEADER_LIMIT_S = 5.0
# The largest case has 100 requests. A shop that asks this often is not selling anything.
MAX_CALLS = 2_000
MAX_AT_ONCE = 250
MAX_CONNECTIONS = 500
MAX_STRANGERS = 256
MAX_CENTS = 1_000_000_000

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
App = Callable[[Scope, Receive, Send], Awaitable[None]]
_ROUTE = re.compile(r"/c/([A-Za-z0-9_-]{1,64})/(authorise|void)")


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
    amount_cents: Annotated[int, Field(ge=0, le=MAX_CENTS)]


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
    charges: dict[str, Charge] = field(default_factory=dict)
    live: dict[str, Charge] = field(default_factory=dict)
    declined: set[str] = field(default_factory=set)
    errors_left: int = 0
    declines_left: int = 0
    arrivals: int = 0
    in_flight: int = 0
    max_in_flight: int = 0
    abandoned: int = 0
    voids: int = 0
    calls: int = 0
    refused: int = 0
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

    def admits(self) -> bool:
        self.calls += 1
        if self.calls <= MAX_CALLS and self.in_flight < MAX_AT_ONCE:
            return True
        self.refused += 1
        return False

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
        if self.declines_left and request_id not in self.live:
            self.declines_left -= 1
            self.declined.add(request_id)
            return "decline"
        return "approve"

    def capture(self, body: AuthoriseBody) -> Charge:
        charge = self.live.get(body.request_id)
        if charge is None:
            charge = Charge(f"ch_{secrets.token_hex(8)}", body.request_id, body.amount_cents)
            self.live[body.request_id] = self.charges[charge.charge_id] = charge
        return charge

    def void(self, charge_id: str) -> bool:
        self.last_activity = time.monotonic()
        charge = self.charges.get(charge_id)
        if charge is None:
            return False
        if charge.captured:
            charge.captured = False
            self.voids += 1
            del self.live[charge.request_id]
        return True

    def snapshot(self) -> dict[str, Any]:
        return {
            "charges": [vars(c) for c in self.charges.values()],
            "arrivals": self.arrivals,
            "in_flight": self.in_flight,
            "max_in_flight": self.max_in_flight,
            "abandoned": self.abandoned,
            "voids": self.voids,
            "refused": self.refused,
            "opened_by": self.opened_by,
            "idle_ms": int((time.monotonic() - self.last_activity) * 1000),
        }


async def _hung_up(receive: Receive) -> None:
    while (await receive())["type"] != "http.disconnect":
        pass


async def _wait_or_hang_up(receive: Receive, waits: Callable[[], Awaitable[object]]) -> bool:
    """True when the wait finished, False when the caller went away first."""
    gone = asyncio.ensure_future(_hung_up(receive))
    done = asyncio.ensure_future(waits())
    try:
        await asyncio.wait({gone, done}, return_when=asyncio.FIRST_COMPLETED)
        return not gone.done()
    finally:
        gone.cancel()
        done.cancel()


async def _answer(send: Send, status: int, body: object, *, last: bool = False) -> None:
    """`last` ends the connection, so nobody has to read what the caller still wants to send."""
    data = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", b"%d" % len(data))]
    if last:
        headers.append((b"connection", b"close"))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": data})


def _too_big(scope: Scope, limit: int) -> int | None:
    """The status that refuses this body by its headers alone, or None when it may be read."""
    length = next((v for k, v in scope["headers"] if k == b"content-length"), None)
    if length is None:
        return 411
    return None if length.isdigit() and len(length) < 10 and int(length) <= limit else 413


async def _read(receive: Receive) -> bytes | None:
    body = bytearray()
    with suppress(TimeoutError):
        async with asyncio.timeout(BODY_LIMIT_S):
            while len(body) <= MAX_BODY:
                message = await receive()
                if message["type"] != "http.request":
                    return None
                body += message.get("body", b"")
                if not message.get("more_body"):
                    return bytes(body)
    return None


class Desk:
    """Every channel, and the port that applications may call."""

    def __init__(self) -> None:
        self.channels: dict[str, Channel] = {}

    def owner_of(self, path: str) -> str | None:
        """The channel a path belongs to, if there is one."""
        found = _ROUTE.fullmatch(path)
        return found[1] if found and found[1] in self.channels else None

    async def public(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        token = self.owner_of(scope["path"])
        if token is None:
            return await _answer(send, 404, {"error": "not_found"}, last=True)
        channel = self.channels[token]
        if scope["method"] != "POST":
            return await _answer(send, 405, {"error": "post_only"}, last=True)
        if refused := _too_big(scope, MAX_BODY):
            return await _answer(send, refused, {"error": "body_size"}, last=True)
        if not channel.admits():
            return await _answer(send, 503, {"error": "too_many_calls"}, last=True)
        body = await _read(receive)
        if body is None:
            return await _answer(send, 408, {"error": "no_body"}, last=True)
        try:
            if scope["path"].endswith("/void"):
                await self._void(channel, VoidBody.model_validate_json(body), send)
            else:
                wanted = AuthoriseBody.model_validate_json(body)
                await self._authorise(channel, wanted, receive, send)
        except ValidationError:
            await _answer(send, 422, {"error": "invalid"})

    async def _authorise(
        self, channel: Channel, body: AuthoriseBody, receive: Receive, send: Send
    ) -> None:
        fate = channel.fate(body.request_id)
        epoch = channel.epoch
        channel.arrive()
        answered = False
        try:
            # A caller that hangs up before the decision was never answered, so nothing is captured.
            waited = await _wait_or_hang_up(receive, channel.gate.wait)
            if not waited or channel.epoch != epoch:
                return await _answer(send, 499, {"error": "gone"}, last=True)
            latency_s = channel.plan.latency_ms / 1000
            if not await _wait_or_hang_up(receive, lambda: asyncio.sleep(latency_s)):
                return await _answer(send, 499, {"error": "gone"}, last=True)
            answered = True
            if fate == "error":
                return await _answer(send, 503, {"error": "unavailable"})
            if fate == "decline":
                return await _answer(send, 402, {"error": "declined"})
            charge = channel.capture(body)
            await _answer(send, 200, {"charge_id": charge.charge_id, "status": "captured"})
        finally:
            channel.leave(abandoned=not answered)

    async def _void(self, channel: Channel, body: VoidBody, send: Send) -> None:
        if channel.void(body.charge_id):
            await _answer(send, 200, {"charge_id": body.charge_id, "status": "voided"})
        else:
            await _answer(send, 404, {"error": "unknown_charge"})


def _locked(app: App, secret: str) -> App:
    """Checks the secret and the size before anything reads the body."""

    async def guarded(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        given = next((v for k, v in scope["headers"] if k == b"x-admin-secret"), b"")
        if not hmac.compare_digest(given, secret.encode()):
            return await _answer(send, 404, {"error": "not_found"}, last=True)
        if scope["method"] == "PUT" and (refused := _too_big(scope, MAX_ADMIN_BODY)):
            return await _answer(send, refused, {"error": "body_size"}, last=True)
        await app(scope, receive, send)

    return guarded


def build_admin(desk: Desk, secret: str) -> App:
    admin = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def find(token: str) -> Channel:
        channel = desk.channels.get(token)
        if channel is None:
            raise HTTPException(404)
        return channel

    @admin.get("/ready")
    async def ready() -> dict[str, bool]:
        return {"ready": True}

    @admin.post("/channels")
    async def create() -> dict[str, str]:
        token = secrets.token_urlsafe(18)
        desk.channels[token] = Channel()
        return {"channel": token}

    @admin.delete("/channels/{token}")
    async def delete(token: str) -> None:
        find(token).close()
        del desk.channels[token]

    @admin.put("/channels/{token}/plan")
    async def configure(token: str, plan: Plan) -> None:
        find(token).close()
        desk.channels[token] = Channel(plan)

    @admin.get("/channels/{token}")
    async def state(token: str) -> dict[str, Any]:
        return find(token).snapshot()

    @admin.post("/channels/{token}/wait-held")
    async def wait_held(token: str, timeout_ms: int = 2_000) -> dict[str, bool]:
        channel = find(token)
        try:
            await asyncio.wait_for(channel.held.wait(), min(timeout_ms, 10_000) / 1000)
        except TimeoutError:
            return {"held": False}
        return {"held": channel.in_flight > 0}

    @admin.post("/channels/{token}/arm-crash")
    async def arm(token: str) -> None:
        find(token).armed = True

    @admin.post("/channels/{token}/finish-crash")
    async def finish_crash(token: str) -> None:
        """For links that hide a hang-up: drops what the dead process was waiting for."""
        channel = find(token)
        if not channel.gate.is_set():
            channel.epoch += 1
            channel.open("harness")

    @admin.post("/channels/{token}/clear-faults")
    async def clear(token: str) -> None:
        channel = find(token)
        channel.open("harness")
        channel.errors_left = channel.declines_left = 0

    return _locked(admin, secret)


def build_apps(secret: str) -> tuple[App, App]:
    desk = Desk()
    return desk.public, build_admin(desk, secret)


def guarded_protocol(desk: Desk) -> type[H11Protocol]:
    """Connections that name no channel are few and short, and no channel can take them all."""
    strangers: dict[H11Protocol, asyncio.TimerHandle] = {}
    known: dict[str, dict[H11Protocol, None]] = {}

    class Guarded(H11Protocol):
        _channel: str | None = None

        def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
            super().connection_made(transport)
            sock = transport.get_extra_info("socket")
            if sock is not None:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            if len(strangers) >= MAX_STRANGERS:
                oldest = next(iter(strangers))
                strangers.pop(oldest).cancel()
                oldest.transport.abort()
            loop = asyncio.get_running_loop()
            strangers[self] = loop.call_later(HEADER_LIMIT_S, transport.abort)

        def data_received(self, data: bytes) -> None:
            super().data_received(data)
            if self in strangers and self.scope is not None:
                self._recognise(desk.owner_of(self.scope["path"]))

        def _recognise(self, token: str | None) -> None:
            if token is None:
                return
            strangers.pop(self).cancel()
            peers = known.setdefault(token, {})
            if len(peers) >= MAX_CONNECTIONS:
                oldest = next(iter(peers))
                del peers[oldest]
                oldest.transport.abort()
            peers[self] = None
            self._channel = token

        def connection_lost(self, exc: Exception | None) -> None:
            if timer := strangers.pop(self, None):
                timer.cancel()
            if self._channel is not None:
                peers = known.get(self._channel, {})
                peers.pop(self, None)
                if not peers:
                    known.pop(self._channel, None)
            super().connection_lost(exc)

    return Guarded


def _listen(host: str, port: int) -> socket.socket:
    # With the protocol named, asyncio turns Nagle's algorithm off on what it accepts here.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(512)
    return sock


async def serve(host: str, port: int, admin_port: int, secret: str) -> None:
    desk = Desk()
    sockets = [_listen(host, port), _listen("127.0.0.1", admin_port)]
    limits: dict[str, Any] = {
        "log_level": "critical",
        "timeout_keep_alive": 75,
        "lifespan": "off",
        "interface": "asgi3",
        "ws": "none",
        "h11_max_incomplete_event_size": MAX_HEADERS,
    }
    servers = [
        uvicorn.Server(uvicorn.Config(desk.public, http=guarded_protocol(desk), **limits)),
        uvicorn.Server(uvicorn.Config(build_admin(desk, secret), http="h11", **limits)),
    ]
    print(*(sock.getsockname()[1] for sock in sockets), flush=True)

    # The parent keeps our stdin open, so its death takes this process with it.
    asyncio.get_running_loop().add_reader(sys.stdin.fileno(), lambda: os._exit(0))
    await asyncio.gather(
        *(server.serve(sockets=[sock]) for server, sock in zip(servers, sockets, strict=True))
    )


def _raise_file_limit() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft < 8_192:
        with suppress(ValueError, OSError):
            wanted = 8_192 if hard == resource.RLIM_INFINITY else min(8_192, hard)
            resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))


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
    _raise_file_limit()
    asyncio.run(serve(args.host, args.port, args.admin_port, run_secret))
