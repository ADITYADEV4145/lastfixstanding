"""A trial waits until Fly.io will carry all of its connections."""

from __future__ import annotations

import pytest
from lastfix.lifecycle import network
from lastfix.lifecycle.network import Pace


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(network, "CONNECTIONS_PER_S", 10.0)
    monkeypatch.setattr(network.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(network.asyncio, "sleep", clock.sleep)
    return clock


async def test_it_waits_only_for_what_is_missing(clock: Clock) -> None:
    pace = Pace()
    await pace.room(120)
    assert clock.now == 0
    pace.spend(200)
    await pace.room(120)
    assert clock.now == pytest.approx(7)


async def test_a_long_rest_stores_no_more_than_the_limit(clock: Clock) -> None:
    pace = Pace()
    clock.now = 1_000
    pace.spend(250)
    await pace.room(120)
    assert clock.now == pytest.approx(1_012)


async def test_after_lost_connections_it_starts_from_nothing(clock: Clock) -> None:
    pace = Pace()
    pace.empty()
    await pace.room(120)
    assert clock.now == pytest.approx(12)
