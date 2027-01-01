"""Whose answer it is. Local, nothing here reaches Fly.io."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from lastfix.evaluation.cases import fixed_cases
from lastfix.evaluation.errors import ForeignAnswerError
from lastfix.evaluation.replay import DISCONNECTED, Replayer
from lastfix.evaluation.workload import HarnessTiming, build_trace
from lastfix.lifecycle.network import Pace
from lastfix.lifecycle.runtime import SIGNATURE, SpritesRuntime

from tests.unit.test_eval_support import evaluator

OURS = {SIGNATURE: "ours"}


def replayer(headers: dict[str, str]) -> tuple[Replayer, list[httpx.Request]]:
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(502, json={}, headers=headers)

    runtime = SpritesRuntime.__new__(SpritesRuntime)
    runtime.base_url, runtime._signature = "http://shop", "ours"
    runtime._owner = SimpleNamespace(
        pace=Pace(),  # type: ignore[assignment]
        http=lambda base: httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(answer)),
    )
    case = next(c for c in fixed_cases() if c.case_id == "flash-sale")
    trace = build_trace(case, 1, HarnessTiming())
    return Replayer(runtime.client(), trace, evaluator()._fixture, 1_000), asked


async def test_the_shops_own_502_stays_its_answer() -> None:
    sender, _ = replayer(OURS)
    assert (await sender.send("b", "r", 1)).status == 502


@pytest.mark.parametrize("headers", [{}, {SIGNATURE: "another trial"}])
async def test_an_answer_from_anyone_else_ends_the_trial_and_is_not_sent_again(
    headers: dict[str, str],
) -> None:
    sender, asked = replayer(headers)
    with pytest.raises(ForeignAnswerError, match="502, which is not the application's answer"):
        await sender.send("b", "r", 1)
    assert len(asked) == 1
    with pytest.raises(ForeignAnswerError, match="was not delivered"):
        await sender.run()


async def test_only_while_the_evaluator_keeps_the_shop_down_is_it_a_dropped_connection() -> None:
    sender, _ = replayer({})
    sender.going_down = True
    assert (await sender.send("b", "r", 1)).outcome == DISCONNECTED
    sender.back_up.set()
    with pytest.raises(ForeignAnswerError):
        await asyncio.wait_for(sender.send("b", "r", 1), 5)
