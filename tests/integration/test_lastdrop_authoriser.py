from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from forkcast.contracts.models import ScenarioParams
from forkcast.evaluation import AuthoriserChannel, HarnessTiming, ProcessAuthoriserProvider

from tests.unit.test_eval_support import local_sandbox

TIMING = HarnessTiming(hold_limit_ms=150)


@pytest.fixture
async def channel(tmp_path: Path) -> AsyncIterator[AuthoriserChannel]:
    async with ProcessAuthoriserProvider().open(local_sandbox(tmp_path)) as opened:
        yield opened


@pytest.fixture
async def shop(channel: AuthoriserChannel) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=channel.app_url, trust_env=False) as client:
        yield client


async def ask(shop: httpx.AsyncClient, request_id: str) -> httpx.Response:
    return await shop.post("/authorise", json={"request_id": request_id, "amount_cents": 1})


async def test_one_charge_per_request_until_it_is_voided(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    first, again = (await ask(shop, "r1")).json(), (await ask(shop, "r1")).json()
    assert first == again and first["status"] == "captured"
    for _ in range(2):
        assert (await shop.post("/void", json={"charge_id": first["charge_id"]})).status_code == 200
    assert (await shop.post("/void", json={"charge_id": "nope"})).status_code == 404
    fresh = (await ask(shop, "r1")).json()
    assert fresh["charge_id"] != first["charge_id"]
    ledger = await channel.ledger()
    assert [c.captured for c in ledger.charges] == [False, True]
    assert ledger.voids == 1


async def test_refusals_come_first_and_declines_are_final(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    params = ScenarioParams(buyers=4, auth_error_first=1, auth_decline_first=1)
    await channel.configure(params, TIMING)
    codes = [(await ask(shop, r)).status_code for r in ("a", "a", "a", "b")]
    assert codes == [503, 402, 402, 200]
    assert [c.request_id for c in (await channel.ledger()).charges] == ["b"]


async def test_hold_ends_by_count_or_by_time(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    await channel.configure(ScenarioParams(buyers=3, auth_hold_for=3), TIMING)
    await asyncio.gather(*(ask(shop, r) for r in "abc"))
    ledger = await channel.ledger()
    assert (ledger.max_in_flight, ledger.opened_by) == (3, "count")

    await channel.configure(ScenarioParams(buyers=3, auth_hold_for=3), TIMING)
    reply = await ask(shop, "a")
    assert reply.status_code == 200
    ledger = await channel.ledger()
    assert (ledger.arrivals, ledger.opened_by) == (1, "time")


async def test_a_caller_that_dies_before_the_decision_is_not_charged(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    await channel.configure(ScenarioParams(buyers=2, restart_during_auth=True), TIMING)
    assert not await channel.wait_held(20)
    with pytest.raises(httpx.ReadTimeout):
        waiting = asyncio.create_task(channel.wait_held(2_000))
        await shop.post("/authorise", json={"request_id": "a", "amount_cents": 1}, timeout=0.2)
    assert await waiting
    await channel.arm_crash()
    # The timed-out call above hung up before the crash was armed, so end the hold by hand.
    await channel.finish_crash()
    ledger = await channel.ledger()
    assert (ledger.charges, ledger.abandoned, ledger.in_flight) == ([], 1, 0)
    assert (await ask(shop, "a")).status_code == 200


async def test_calls_still_held_after_a_crash_are_dropped(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    await channel.configure(ScenarioParams(buyers=2, restart_during_auth=True), TIMING)
    call = asyncio.create_task(ask(shop, "a"))
    assert await channel.wait_held(2_000)
    await channel.finish_crash()
    assert (await call).status_code == 499
    assert (await channel.ledger()).charges == []


async def test_the_application_side_cannot_reach_the_controls(
    channel: AuthoriserChannel, shop: httpx.AsyncClient
) -> None:
    root = channel.app_url.split("/c/")[0]
    async with httpx.AsyncClient(trust_env=False) as stranger:
        for path in ("/ready", "/channels", "/docs", "/openapi.json", "/c/guess/authorise"):
            body = {"request_id": "x", "amount_cents": 1}
            assert (await stranger.get(root + path)).status_code in (404, 405)
            assert (await stranger.post(root + path, json=body)).status_code in (404, 405)
        admin = str(channel._admin.base_url).rstrip("/")  # type: ignore[attr-defined]
        assert (await stranger.get(f"{admin}/ready")).status_code == 404
        wrong = {"x-admin-secret": "0" * 64}
        assert (await stranger.post(f"{admin}/channels", headers=wrong)).status_code == 404


async def test_two_applications_do_not_share_a_ledger(tmp_path: Path) -> None:
    provider = ProcessAuthoriserProvider()
    sandbox = local_sandbox(tmp_path)
    async with provider.open(sandbox) as one, provider.open(sandbox) as two:
        async with httpx.AsyncClient(base_url=one.app_url, trust_env=False) as client:
            assert (await ask(client, "r1")).status_code == 200
        assert len((await one.ledger()).charges) == 1
        assert (await two.ledger()).charges == []


async def test_one_process_serves_every_sandbox_until_it_is_closed(tmp_path: Path) -> None:
    provider = ProcessAuthoriserProvider(keep_running=True)
    sandbox = local_sandbox(tmp_path)
    async with provider.open(sandbox) as first, provider.open(sandbox) as second:
        assert first.app_url != second.app_url
        async with httpx.AsyncClient(base_url=first.app_url, trust_env=False) as shop:
            await ask(shop, "r1")
        assert len((await first.ledger()).charges) == 1
        assert (await second.ledger()).charges == []
        running = provider._process
    async with provider.open(sandbox):
        assert provider._process is running and running is not None

    running.kill()
    await running.wait()
    async with provider.open(sandbox) as after:
        assert (await after.ledger()).charges == []
        assert provider._process is not running
    last = provider._process
    await provider.close()
    await provider.close()
    assert last is not None and last.returncode is not None
