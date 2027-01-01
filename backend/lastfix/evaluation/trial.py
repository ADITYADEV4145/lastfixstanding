from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import httpx

from ..contracts.interfaces import TargetRuntime
from ..contracts.models import (
    InvariantId,
    InvariantResult,
    StoreOrder,
    StoreState,
    Verdict,
    WorkloadCase,
)
from .assets import Fixture
from .authoriser import AuthoriserChannel, Ledger
from .errors import ApplicationStartError, StoreContractError
from .invariants import Observation, Wish, check, describes, same_verdict
from .replay import DISCONNECTED, Answer, Replay, Replayer, loses_answers
from .workload import INVALID, OTHER_QUANTITY, HarnessTiming, Trace

ClientFactory = Callable[[TargetRuntime], httpx.AsyncClient]

_STATE_CHECKS = [i for i in InvariantId if i is not InvariantId.RESPONSES_TRUTHFUL]
_FINAL_CHECKS = [InvariantId.SALES_WITHIN_STOCK, InvariantId.IDEMPOTENT_REQUESTS]
_HOLDS = {
    None: "not used",
    "count": "ended when enough purchases were waiting",
    "time": "ended at its time limit",
    "crash": "ended when the application died",
    "harness": "ended by the evaluator",
}
_DRAIN_LIMIT_S = 10
INVALID_TIMEOUT_MS = 5_000
_POLL_S = 0.02
# Reading the store of a Sprite is a call to its API, so long waits ask less and less often.
_SLOWEST_POLL_S = 0.25


def direct_client(base_url: str) -> httpx.AsyncClient:
    """A new connection for every request, so several workers all get a share of them."""
    return httpx.AsyncClient(
        base_url=base_url,
        limits=httpx.Limits(max_connections=None, max_keepalive_connections=0),
        trust_env=False,
        verify=base_url.startswith("https"),
    )


def plain_client(runtime: TargetRuntime) -> httpx.AsyncClient:
    return direct_client(runtime.base_url)


@dataclass(slots=True)
class TrialOutcome:
    invariants: list[InvariantResult]
    replay: Replay = field(default_factory=Replay)
    state: StoreState | None = None
    evidence: list[str] = field(default_factory=list)


class Trial:
    """One case, one seed, against an application that has just been started from clean."""

    def __init__(
        self,
        case: WorkloadCase,
        trace: Trace,
        runtime: TargetRuntime,
        channel: AuthoriserChannel,
        fixture: Fixture,
        timing: HarnessTiming,
        client: httpx.AsyncClient,
    ) -> None:
        self._case = case
        self._trace = trace
        self._runtime = runtime
        self._channel = channel
        self._fixture = fixture
        self._timing = timing
        self._client = client
        self._replayer = Replayer(client, trace, fixture, timing.client_timeout_ms)
        self._late_answers: list[Answer] = []
        self._requests = {
            b.request_id: Wish(b.buyer_id, fixture.item_id, trace.quantity) for b in trace.buyers
        }

    async def run(self) -> TrialOutcome:
        problems = await self._preflight()
        try:
            replay, crashed = await self._replay()
            if not crashed and any(a.outcome == DISCONNECTED for a in replay.answers):
                await self._runtime.check_route()
            state, ledger = await self._settle()
        except StoreContractError as exc:
            return TrialOutcome(same_verdict(self._case.invariants, Verdict.FAIL, str(exc)))
        except ApplicationStartError as exc:
            text = f"the application did not come back after it was killed: {exc}"[:500]
            return TrialOutcome(same_verdict(self._case.invariants, Verdict.FAIL, text))

        seen = self._observe(state, replay, problems)
        evidence = [
            f"authoriser: {ledger.arrivals} calls, at most {ledger.max_in_flight} at once, "
            f"{ledger.voids} voided, "
            f"{ledger.abandoned} cut off, hold {_HOLDS[ledger.opened_by]}"
        ]
        if ledger.refused:
            evidence.append(
                f"authoriser: {ledger.refused} calls refused, because there were so many"
            )
        if all(r.verdict is Verdict.PASS for r in check(seen, self._case.invariants)):
            try:
                state_after, notes = await self._probe(state, problems)
            except StoreContractError as exc:
                return TrialOutcome(same_verdict(self._case.invariants, Verdict.FAIL, str(exc)))
            seen = self._observe(state_after, replay, problems)
            evidence += notes
        results = check(seen, self._case.invariants)
        if self._case.params.restart_during_auth and not crashed:
            evidence.append("no authorisation was ever outstanding, so the crash was not injected")
            results = [
                r.model_copy(update={"verdict": Verdict.UNSUPPORTED})
                if r.verdict is Verdict.PASS
                else r
                for r in results
            ]
        return TrialOutcome(results, replay, state, evidence)

    def _observe(self, state: StoreState, replay: Replay, problems: Sequence[str]) -> Observation:
        return Observation(
            fixture=self._fixture,
            state=state,
            answers=[*replay.answers, *self._late_answers],
            requests=self._requests,
            restarted=self._case.params.restart_during_auth,
            loses_answers=loses_answers(self._case.params),
            probe_problems=list(problems),
        )

    async def _preflight(self) -> list[str]:
        """The parts of the HTTP contract the workload itself never touches."""
        problems = []
        health = await self._get("/health")
        if health != {"status": "ok", "api_version": "1"}:
            problems.append("GET /health no longer answers as agreed")
        expected = {
            "item_id": self._fixture.item_id,
            "name": self._fixture.name,
            "price_cents": self._fixture.price_cents,
            "stock": self._case.params.initial_stock,
        }
        if await self._get(f"/items/{self._fixture.item_id}") != expected:
            problems.append("GET /items no longer answers as agreed")
        for path in ("/items/no-such-item", "/orders/no-such-order"):
            if (status := await self._status(path)) != 404:
                problems.append(f"GET {path} answered {status}, not 404")
        problems += await self._send_invalid()
        return problems

    async def _send_invalid(self) -> list[str]:
        """What these leave behind shows later, as an order, a charge or stock without a request."""
        problems = []
        for number, wrong in enumerate(INVALID):
            for _ in range(2):
                answer = await self._replayer.send(
                    "b-invalid",
                    f"{self._trace.probe_request_id}-{number}",
                    wrong.quantity,
                    INVALID_TIMEOUT_MS,
                    item_id="no-such-item" if wrong.unknown_item else None,
                )
                if answer.outcome != DISCONNECTED:
                    break
            if answer.status != wrong.status:
                problems.append(f"{wrong.what} was answered {answer.outcome}, not {wrong.status}")
        return problems

    async def _status(self, path: str) -> int | None:
        try:
            return (await self._client.get(path, timeout=5)).status_code
        except httpx.HTTPError:
            return None

    async def _get(self, path: str) -> object:
        try:
            reply = await self._client.get(path, timeout=5)
            return reply.json() if reply.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def _replay(self) -> tuple[Replay, bool]:
        if not self._case.params.restart_during_auth:
            return await self._replayer.run(), False
        self._replayer.expect_restart = True
        workload = asyncio.create_task(self._replayer.run())
        try:
            crashed = await self._crash()
            self._replayer.back_up.set()
            return await workload, crashed
        finally:
            workload.cancel()

    async def _crash(self) -> bool:
        wait_ms = self._timing.crash_wait_ms + self._timing.hold_limit_ms
        if not await self._channel.wait_held(wait_ms):
            await self._channel.clear_faults()
            return False
        await self._channel.arm_crash()
        self._replayer.going_down = True
        await self._runtime.kill_and_restart()
        await self._channel.finish_crash()
        return True

    async def _read(self) -> tuple[StoreState, Ledger]:
        ledger = await self._channel.ledger()
        state = await self._runtime.read_state()
        return state.model_copy(update={"charges": ledger.charges}), ledger

    async def _settle(self) -> tuple[StoreState, Ledger]:
        """Waits until the shop is quiet and consistent, or until it has had its fair chance."""
        restart = self._case.params.restart_during_auth
        limit_ms = self._timing.settle_after_restart_ms if restart else self._timing.settle_ms
        started = time.monotonic()
        pause = _POLL_S
        previous: StoreState | None = None
        while True:
            state, ledger = await self._read()
            quiet = ledger.in_flight == 0 and ledger.idle_ms >= self._timing.quiet_ms
            if quiet and state == previous and self._consistent(state):
                return state, ledger
            waited = time.monotonic() - started
            if quiet and self._beyond_repair(state):
                return state, ledger
            if waited > limit_ms / 1000 and (quiet or waited > _DRAIN_LIMIT_S):
                return state, ledger
            previous = state if quiet else None
            await asyncio.sleep(pause)
            pause = min(pause * 1.5, _SLOWEST_POLL_S)

    def _consistent(self, state: StoreState) -> bool:
        seen = Observation(self._fixture, state, answers=[], requests=self._requests)
        return all(r.verdict is Verdict.PASS for r in check(seen, _STATE_CHECKS))

    def _beyond_repair(self, state: StoreState) -> bool:
        """A confirmed order is final, so waiting cannot undo one too many."""
        seen = Observation(self._fixture, state, answers=[], requests=self._requests)
        return any(r.verdict is Verdict.FAIL for r in check(seen, _FINAL_CHECKS))

    async def _probe(self, state: StoreState, problems: list[str]) -> tuple[StoreState, list[str]]:
        """Quiet follow-ups with a certain right answer.

        Without them an application could pass every check by never selling anything, or by
        knowing only one item and one price.
        """
        await self._channel.clear_faults()
        notes: list[str] = []
        order = next((o for o in state.orders if o.status == "confirmed"), None)
        if order is not None:
            again = await self._replayer.send(order.buyer_id, order.request_id, order.quantity)
            wish = self._requests[order.request_id]
            if again.status != 200 or not _describes(again.body, order, wish):
                problems.append(
                    f"repeating a finished request answered {again.outcome}, not 200 and its order"
                )
            looked_up = await self._get(f"/orders/{order.order_id}")
            if not _describes(looked_up, order, wish):
                problems.append("GET /orders does not return a confirmed order")

        other = self._fixture.others[0]
        bought = await self._follow_up("other", other.item_id, OTHER_QUANTITY)
        if bought.status != 201:
            problems.append(f"one buyer of {OTHER_QUANTITY} {other.name} got {bought.outcome}")
        notes.append(f"one more buyer asked for {OTHER_QUANTITY} {other.name}: {bought.outcome}")
        if state.stock > 0:
            late = await self._follow_up("late", self._fixture.item_id, 1)
            if late.status != 201:
                problems.append(
                    f"with {state.stock} left and nobody else buying, a buyer got {late.outcome}"
                )
            notes.append(f"with {state.stock} left, one more buyer asked and got {late.outcome}")
        after, _ = await self._settle()
        return after, notes

    async def _follow_up(self, name: str, item_id: str, quantity: int) -> Answer:
        buyer_id, request_id = f"b-{name}-buyer", f"{self._trace.probe_request_id}-{name}"
        self._requests[request_id] = Wish(buyer_id, item_id, quantity)
        answer = await self._replayer.send(buyer_id, request_id, quantity, item_id=item_id)
        self._late_answers.append(answer)
        return answer


def _describes(body: object, order: StoreOrder, wish: Wish) -> bool:
    return isinstance(body, dict) and describes(body, order.order_id, order.request_id, wish)
