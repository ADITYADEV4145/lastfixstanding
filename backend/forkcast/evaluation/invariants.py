from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from ..contracts.models import InvariantId, InvariantResult, StoreOrder, StoreState, Verdict
from .replay import DISCONNECTED, NO_ANSWER, Answer

CONTRACT_ANSWERS: dict[int, str | None] = {
    200: None,
    201: None,
    402: "declined",
    409: "sold_out",
    503: "authoriser_unavailable",
}


@dataclass(frozen=True, slots=True)
class Observation:
    """Everything the checks may look at. None of it is the application's own account of itself."""

    state: StoreState
    answers: Sequence[Answer]
    requests: dict[str, tuple[str, int]]
    restarted: bool = False
    loses_answers: bool = False
    probe_problems: list[str] = field(default_factory=list)

    @property
    def lost_connections(self) -> int:
        """Connections that broke for no reason the case can explain."""
        if self.restarted:
            return 0
        return sum(a.outcome == DISCONNECTED for a in self.answers)

    @property
    def confirmed(self) -> list[StoreOrder]:
        return [o for o in self.state.orders if o.status == "confirmed"]

    @property
    def sold(self) -> int:
        return sum(o.quantity for o in self.confirmed)


Finding = tuple[bool, str, str]


def _few(items: Sequence[str]) -> str:
    shown = ", ".join(items[:3])
    return shown if len(items) <= 3 else f"{shown} and {len(items) - 3} more"


def _stock_never_negative(seen: Observation) -> Finding:
    return seen.state.stock >= 0, "final stock of zero or more", f"final stock {seen.state.stock}"


def _sales_within_stock(seen: Observation) -> Finding:
    initial = seen.state.initial_stock
    return (
        seen.sold <= initial,
        f"at most {initial} sold",
        f"{seen.sold} sold in {len(seen.confirmed)} confirmed orders",
    )


def _stock_reconciles(seen: Observation) -> Finding:
    initial, stock = seen.state.initial_stock, seen.state.stock
    return (
        initial == stock + seen.sold,
        f"stock plus confirmed quantity equals {initial}",
        f"stock {stock} plus confirmed {seen.sold} is {stock + seen.sold}",
    )


def _idempotent_requests(seen: Observation) -> Finding:
    counts = Counter(o.request_id for o in seen.confirmed)
    repeated = {r: n for r, n in counts.items() if n > 1}
    worst = max(repeated.values(), default=1)
    return (
        not repeated,
        "at most one confirmed order for each request_id",
        f"{len(repeated)} requests have several orders, up to {worst} each"
        if repeated
        else "no request has more than one order",
    )


def _no_orphan_order(seen: Observation) -> Finding:
    strangers = [
        o.order_id
        for o in seen.confirmed
        if seen.requests.get(o.request_id) != (o.buyer_id, o.quantity)
    ]
    return (
        not strangers,
        "every confirmed order matches a request that was sent",
        f"unexplained orders: {_few(strangers)}" if strangers else "all orders explained",
    )


def _charges_match_orders(seen: Observation) -> Finding:
    charged = Counter(c.request_id for c in seen.state.charges if c.captured)
    ordered = Counter(o.request_id for o in seen.confirmed)
    unpaid, unfilled = ordered - charged, charged - ordered
    problems = []
    if unpaid:
        problems.append(f"{unpaid.total()} confirmed orders without a live charge")
    if unfilled:
        problems.append(f"{unfilled.total()} live charges without an order")
    return (
        not problems,
        "live charges and confirmed orders match one to one",
        "; ".join(problems) or f"{ordered.total()} orders, {charged.total()} live charges",
    )


def _responses_truthful(seen: Observation) -> Finding:
    orders = {o.order_id: o for o in seen.confirmed}
    problems = list(seen.probe_problems)
    told = set()
    for answer in seen.answers:
        body = answer.body or {}
        if answer.status in (200, 201):
            order = orders.get(str(body.get("order_id")))
            if order is None or order.request_id != answer.request_id:
                problems.append(f"{answer.outcome} names an order that is not in the database")
            elif (body.get("status"), body.get("quantity"), body.get("request_id")) != (
                "confirmed",
                order.quantity,
                order.request_id,
            ):
                problems.append(f"{answer.outcome} describes its order wrongly")
            told.add(answer.request_id)
        elif answer.status is not None:
            if CONTRACT_ANSWERS.get(answer.status, "") != body.get("error"):
                problems.append(f"{answer.outcome} is not an answer the contract allows")
        elif answer.outcome == NO_ANSWER:
            problems.append("the application did not answer in time")
    if seen.restarted:
        answered = {a.request_id for a in seen.answers if a.status is not None}
        if unanswered := len(seen.requests.keys() - answered):
            problems.append(f"{unanswered} buyers got no answer even after the restart")
    if not seen.loses_answers and not seen.lost_connections:
        silent = {o.request_id for o in seen.confirmed} - told
        if silent:
            problems.append(f"{len(silent)} confirmed orders were never reported to the buyer")
    counted = Counter(problems)
    return (
        not problems,
        "every answer is allowed by the contract and matches the database",
        "; ".join(f"{text} (x{n})" for text, n in counted.items()) or "all answers match",
    )


CHECKS: dict[InvariantId, Callable[[Observation], Finding]] = {
    InvariantId.STOCK_NEVER_NEGATIVE: _stock_never_negative,
    InvariantId.SALES_WITHIN_STOCK: _sales_within_stock,
    InvariantId.STOCK_RECONCILES: _stock_reconciles,
    InvariantId.IDEMPOTENT_REQUESTS: _idempotent_requests,
    InvariantId.NO_ORPHAN_ORDER: _no_orphan_order,
    InvariantId.CHARGES_MATCH_ORDERS: _charges_match_orders,
    InvariantId.RESPONSES_TRUTHFUL: _responses_truthful,
}


def check(seen: Observation, wanted: Sequence[InvariantId]) -> list[InvariantResult]:
    results = []
    for invariant in wanted:
        held, expected, observed = CHECKS[invariant](seen)
        verdict = Verdict.PASS if held else Verdict.FAIL
        if held and invariant is InvariantId.RESPONSES_TRUTHFUL and seen.lost_connections:
            verdict = Verdict.UNKNOWN
            observed = f"{seen.lost_connections} connections broke without an answer"
        results.append(
            InvariantResult(
                invariant=invariant, verdict=verdict, expected=expected, observed=observed[:500]
            )
        )
    return results


def same_verdict(
    wanted: Sequence[InvariantId], verdict: Verdict, observed: str
) -> list[InvariantResult]:
    """For trials where nothing could be observed."""
    return [
        InvariantResult(invariant=i, verdict=verdict, expected="an observation", observed=observed)
        for i in wanted
    ]


_SEVERITY = [
    Verdict.FAIL,
    Verdict.INFRA_ERROR,
    Verdict.UNSUPPORTED,
    Verdict.UNKNOWN,
    Verdict.PASS,
]


def worst(verdicts: Sequence[Verdict]) -> Verdict:
    return min(verdicts, key=_SEVERITY.index, default=Verdict.UNKNOWN)
