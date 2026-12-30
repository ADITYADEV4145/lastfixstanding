"""What a patched shop can do to the authoriser, which runs beside the controller."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from forkcast.evaluation import AuthoriserChannel, ProcessAuthoriserProvider

from tests.unit.test_eval_support import local_sandbox

Pair = tuple[AuthoriserChannel, AuthoriserChannel]
MEGABYTE = 1_000_000


class Flood:
    def __init__(self, provider: ProcessAuthoriserProvider, bad: AuthoriserChannel) -> None:
        self.provider = provider
        self.bad = bad
        self.address = httpx.URL(bad.app_url)
        self.writers: list[asyncio.StreamWriter] = []

    async def send(self, head: str, body: bytes = b"") -> asyncio.StreamReader:
        reader, writer = await asyncio.open_connection("127.0.0.1", self.address.port)
        self.writers.append(writer)
        with contextlib.suppress(ConnectionError):
            writer.write(head.replace("\n", "\r\n").encode() + body)
            await writer.drain()
        return reader

    async def answer(self, head: str, body: bytes = b"") -> int:
        reader = await self.send(head, body)
        with contextlib.suppress(ConnectionError):
            line = await asyncio.wait_for(reader.readline(), 10)
            if line:
                return int(line.split()[1])
        return 0

    def memory_mb(self) -> int:
        assert self.provider._process is not None
        status = Path(f"/proc/{self.provider._process.pid}/status").read_text()
        return int(status.split("VmHWM:")[1].split()[0]) // 1000

    def post(self, path: str = "", *lines: str) -> str:
        path = path or f"{self.address.path}/authorise"
        return "\n".join([f"POST {path} HTTP/1.1", "host: x", *lines, "", ""])

    def close(self) -> None:
        for writer in self.writers:
            writer.close()


@pytest.fixture
async def flood(tmp_path: Path) -> AsyncIterator[tuple[Flood, AuthoriserChannel]]:
    provider = ProcessAuthoriserProvider(keep_running=True)
    sandbox = local_sandbox(tmp_path)
    async with provider.open(sandbox) as bad, provider.open(sandbox) as good:
        attack = Flood(provider, bad)
        yield attack, good
        attack.close()
    await provider.close()


async def pay(channel: AuthoriserChannel, request_id: str) -> tuple[int, float]:
    """One purchase of a well-behaved shop on a connection of its own, and how long it took."""
    started = time.perf_counter()
    async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
        body = {"request_id": request_id, "amount_cents": 1}
        reply = await client.post(f"{channel.app_url}/authorise", json=body)
    return reply.status_code, time.perf_counter() - started


async def test_the_size_and_the_channel_are_checked_before_the_body(
    flood: tuple[Flood, AuthoriserChannel],
) -> None:
    attack, good = flood
    before = attack.memory_mb()
    size = 300 * MEGABYTE
    piece = b"x" * (8 * MEGABYTE)
    long = f"content-length: {size}"
    assert await attack.answer(attack.post("/c/unknown/authorise", long), piece) in (404, 0)
    assert await attack.answer(attack.post("", long), piece) in (413, 0)
    assert await attack.answer(attack.post("", "transfer-encoding: chunked")) == 411
    assert await attack.answer(attack.post("", "content-length: " + "9" * 4_000)) in (400, 413)
    assert await attack.answer(attack.post("", "x: " + "y" * 1_000_000)) in (400, 0)
    nested = b"[" * 4_000
    assert await attack.answer(attack.post("", "content-length: 4000"), nested) == 422
    assert attack.memory_mb() - before < 40
    assert (await pay(good, "r1"))[0] == 200


async def test_the_controls_check_the_secret_before_the_body(
    flood: tuple[Flood, AuthoriserChannel],
) -> None:
    attack, good = flood
    admin = good._admin.base_url  # type: ignore[attr-defined]
    reader, writer = await asyncio.open_connection("127.0.0.1", admin.port)
    attack.writers.append(writer)
    head = "PUT /channels/x/plan HTTP/1.1\nhost: x\ncontent-length: 300000000\n\n"
    writer.write(head.replace("\n", "\r\n").encode())
    assert b" 404 " in await asyncio.wait_for(reader.readline(), 5)


async def test_an_honest_shop_is_served_during_a_flood(
    flood: tuple[Flood, AuthoriserChannel],
) -> None:
    attack, good = flood
    # Connections that say nothing, that never finish a header, and that never send their body.
    for _ in range(400):
        await attack.send("")
    for _ in range(100):
        await attack.send("POST /c/")
    for _ in range(300):
        await attack.send(attack.post("", "content-length: 100"), b"{")
    assert (await pay(good, "during"))[0] == 200

    async def hammer(client: httpx.AsyncClient, lane: int) -> None:
        for n in range(60):
            body = {"request_id": f"{lane}-{n}", "amount_cents": 1}
            with contextlib.suppress(httpx.HTTPError):
                await client.post(f"{attack.bad.app_url}/authorise", json=body)

    limits = httpx.Limits(max_connections=100, max_keepalive_connections=100)
    async with httpx.AsyncClient(trust_env=False, timeout=5, limits=limits) as client:
        lanes = [asyncio.create_task(hammer(client, lane)) for lane in range(50)]
        served = []
        while not all(lane.done() for lane in lanes):
            served.append(await pay(good, f"r{len(served)}"))
            await asyncio.sleep(0.05)
        await asyncio.gather(*lanes)

    assert {status for status, _ in served} == {200}
    assert max(seconds for _, seconds in served) < 2
    ledger = await attack.bad.ledger()
    assert ledger.refused > 0
    assert len(ledger.charges) <= 2_000
    assert len((await good.ledger()).charges) == len(served) + 1
    assert attack.memory_mb() < 200


async def test_a_silent_connection_is_closed(
    flood: tuple[Flood, AuthoriserChannel],
) -> None:
    attack, _ = flood
    reader = await attack.send("")
    assert await asyncio.wait_for(reader.read(), 8) == b""
