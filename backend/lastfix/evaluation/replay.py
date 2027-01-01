from __future__ import annotations

import asyncio
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Final

import httpx

from ..contracts.models import ScenarioParams
from .assets import Fixture
from .errors import ForeignAnswerError
from .workload import Buyer, Trace

GAVE_UP: Final = "gave_up"
NO_ANSWER: Final = "no_answer"
DISCONNECTED: Final = "disconnected"
# The report does not say who set the limit, the impatient client of the case or the harness.
_REPORTED = {GAVE_UP: "timeout", NO_ANSWER: "timeout"}


@dataclass(frozen=True, slots=True)
class Answer:
    """What one attempt got back. `outcome` is an HTTP status or one of the names above."""

    buyer_id: str
    request_id: str
    outcome: str
    body: dict[str, Any] | None
    latency_ms: float

    @property
    def status(self) -> int | None:
        return int(self.outcome) if self.outcome.isdigit() else None


@dataclass(slots=True)
class Replay:
    answers: list[Answer] = field(default_factory=list)
    duration_ms: float = 0.0

    def status_counts(self) -> dict[str, int]:
        counts = Counter(_REPORTED.get(a.outcome, a.outcome) for a in self.answers)
        return dict(sorted(counts.items()))

    def latencies(self) -> list[float]:
        return [a.latency_ms for a in self.answers if a.status is not None]


class Replayer:
    def __init__(
        self, client: httpx.AsyncClient, trace: Trace, fixture: Fixture, timeout_ms: int
    ) -> None:
        self._client = client
        self._trace = trace
        self._item_id = fixture.item_id
        self._timeout_ms = timeout_ms
        self.going_down = False
        self.back_up = asyncio.Event()
        self.expect_restart = False

    async def send(
        self,
        buyer_id: str,
        request_id: str,
        quantity: int,
        timeout_ms: int | None = None,
        *,
        item_id: str | None = None,
    ) -> Answer:
        body = {
            "item_id": item_id or self._item_id,
            "buyer_id": buyer_id,
            "request_id": request_id,
            "quantity": quantity,
        }
        limit_ms = timeout_ms or self._timeout_ms
        started = time.perf_counter()
        parsed: dict[str, Any] | None = None
        try:
            async with asyncio.timeout(limit_ms / 1000):
                reply = await self._client.post("/purchase", json=body)
            outcome = str(reply.status_code)
            try:
                raw = reply.json()
                parsed = raw if isinstance(raw, dict) else None
            except ValueError:
                parsed = None
        except ForeignAnswerError:
            # Only while the evaluator itself keeps the application down is this how a dropped
            # connection looks. At any other time nobody knows what the application received.
            if not self.going_down or self.back_up.is_set():
                raise
            outcome = DISCONNECTED
        except (TimeoutError, httpx.TimeoutException):
            outcome = GAVE_UP if timeout_ms else NO_ANSWER
        except httpx.HTTPError:
            outcome = DISCONNECTED
        latency_ms = (time.perf_counter() - started) * 1000
        return Answer(buyer_id, request_id, outcome, parsed, latency_ms)

    async def _attempt(
        self, out: Replay, buyer: Buyer, timeout_ms: int | None = None, delay_ms: int = 0
    ) -> None:
        await asyncio.sleep(delay_ms / 1000)
        answer = await self.send(buyer.buyer_id, buyer.request_id, self._trace.quantity, timeout_ms)
        out.answers.append(answer)
        if answer.outcome == DISCONNECTED and self.expect_restart:
            await self.back_up.wait()
            out.answers.append(
                await self.send(buyer.buyer_id, buyer.request_id, self._trace.quantity)
            )

    async def _buyer(self, out: Replay, buyer: Buyer) -> None:
        await asyncio.sleep(buyer.start_ms / 1000)
        copies = self._trace.copies
        if self._trace.duplicate_timing == "concurrent":
            async with asyncio.TaskGroup() as group:
                for copy in range(copies):
                    delay_ms = copy * self._trace.copy_gap_ms
                    group.create_task(self._attempt(out, buyer, delay_ms=delay_ms))
            return
        for copy in range(copies):
            last = copy == copies - 1
            await self._attempt(out, buyer, None if last else self._trace.give_up_ms)

    async def run(self) -> Replay:
        out = Replay()
        started = time.perf_counter()
        try:
            async with asyncio.TaskGroup() as group:
                for buyer in self._trace.buyers:
                    group.create_task(self._buyer(out, buyer))
        except BaseExceptionGroup as failed:
            if failed.subgroup(ForeignAnswerError) is None:
                raise
            raise ForeignAnswerError(
                "the workload was not delivered, something else answered for the application"
            ) from failed
        out.duration_ms = (time.perf_counter() - started) * 1000
        return out


def loses_answers(params: ScenarioParams) -> bool:
    """True when the case itself keeps some buyers from hearing the outcome of an attempt."""
    return params.restart_during_auth or params.duplicate_timing == "after_timeout"
