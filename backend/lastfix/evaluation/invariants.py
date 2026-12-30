from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from ..contracts.models import InvariantId, InvariantResult, StoreOrder, StoreState, Verdict
from .assets import Fixture
from .replay import DISCONNECTED, NO_ANSWER, Answer

CONTRACT_ANSWERS: dict[int, str | None] = {
    200: None,
    201: None,
    402: "declined",
    409: "sold_out",
    503: "authoriser_unavailable",
}


class Wish(NamedTuple):
    """What one request asked for. The order, the answer and the charge all have to say the same."""

    buyer_id: str
    item_id: str
    quantity: int


@dataclass(frozen=True, slots=True)
class Observation:
    """Everything the checks may look at. None of it is the application's own account of itself."""

    fixture: Fixture
    state: StoreState
    answers: Sequence[Answer]
    requests: Mapping[str, Wish]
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
    def shelves(self) -> list[Shelf]:
        others = self.state.other_stock
        shelves = [
            (self.fixture.item_id, self.state.initial_stock, self.state.stock),
            *((i.item_id, i.stock, others.get(i.item_id, 0)) for i in self.fixture.others),
        ]
        return [
            Shelf(name, before, after, [o for o in self.confirmed if o.item_id == name])
            for name, before, after in shelves
        ]


class Shelf(NamedTuple):
    """One item: what there was, what is left, and the confirmed orders for it."""

    item_id: str
    initial: int
    stock: int
    orders: list[StoreOrder]

    @property
    def sold(self) -> int:
        return sum(o.quantity for o in self.orders)


Finding = tuple[bool, str, str]


def _few(items: Sequence[str]) -> str:
    shown = ", ".join(items[:3])
    return shown if len(items) <= 3 else f"{shown} and {len(items) - 3} more"


def _worst_shelf(seen: Observation, wrong: Callable[[Shelf], bool]) -> tuple[bool, Shelf, str]:
    """The first item that breaks a rule, or the scarce one. Only other items are named."""
    shelves = seen.shelves
    bad = next((s for s in shelves if wrong(s)), None)
    shelf = bad or shelves[0]
    return bad is None, shelf, f"{shelf.item_id}: " if shelf is not shelves[0] else ""


def _stock_never_negative(seen: Observation) -> Finding:
    held, shelf, name = _worst_shelf(seen, lambda s: s.stock < 0)
    return held, "final stock of zero or more", f"{name}final stock {shelf.stock}"


def _sales_within_stock(seen: Observation) -> Finding:
    held, shelf, name = _worst_shelf(seen, lambda s: s.sold > s.initial)
    return (
        held,
        f"{name}at most {shelf.initial} sold",
        f"{name}{shelf.sold} sold in {len(shelf.orders)} confirmed orders",
    )


def _stock_reconciles(seen: Observation) -> Finding:
    held, shelf, name = _worst_shelf(seen, lambda s: s.initial != s.stock + s.sold)
    return (
        held,
        f"{name}stock plus confirmed quantity equals {shelf.initial}",
        f"{name}stock {shelf.stock} plus confirmed {shelf.sold} is {shelf.stock + shelf.sold}",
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
        if seen.requests.get(o.request_id) != (o.buyer_id, o.item_id, o.quantity)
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
    owed = {
        name: seen.fixture.price(wish.item_id) * wish.quantity
        for name, wish in seen.requests.items()
    }
    wrong = [
        f"{c.amount_cents} instead of {owed[c.request_id]}"
        for c in seen.state.charges
        if c.captured and c.amount_cents != owed.get(c.request_id, c.amount_cents)
    ]
    if wrong:
        problems.append(f"{len(wrong)} charges of a wrong amount in cents, such as {wrong[0]}")
    return (
        not problems,
        "live charges and confirmed orders match one to one, each for price times quantity",
        "; ".join(problems) or f"{ordered.total()} orders, {charged.total()} live charges",
    )


def describes(body: Mapping[str, object], order_id: str, request_id: str, wish: Wish) -> bool:
    """True when an answer holds the six agreed fields with what was asked for."""
    agreed = {"request_id": request_id, "status": "confirmed", **wish._asdict()}
    return str(body.get("order_id")) == order_id and all(
        body.get(name) == value for name, value in agreed.items()
    )


def _responses_truthful(seen: Observation) -> Finding:
    orders = {o.order_id: o for o in seen.confirmed}
    problems = list(seen.probe_problems)
    told = set()
    for answer in seen.answers:
        body = answer.body or {}
        if answer.status in (200, 201):
            order = orders.get(str(body.get("order_id")))
            wish = seen.requests.get(answer.request_id)
            if order is None or order.request_id != answer.request_id:
                problems.append(f"{answer.outcome} names an order that is not in the database")
            elif wish is None or not describes(body, order.order_id, order.request_id, wish):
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
